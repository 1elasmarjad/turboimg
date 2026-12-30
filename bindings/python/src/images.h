/* Pixel memory and the image object, in C because every operation makes one of each: in Python that took
 * 900 ns, more than Pillow needs for a whole small crop. `_core/pyimages.py` holds the same two classes in
 * Python, for when this file isn't built; keep them alike. */

enum { ONE = 1, TWO, THREE, FOUR, WORD, INT, REAL }; /* how a pixel reads: bytes by band count, u16, i32, f32 */
typedef struct { PyObject *name; int type, bands, pixelsize, kind, palette, alpha; } Mode;
static Mode modes[32];
static int mode_count;

/* What images(...) hands over. */
static PyObject *make_palette, *run_plan, *describe_layout, *plain_size;
/* ti_fill, for clearing big blocks on several threads */
static int32_t (*fill)(uint32_t, uint64_t, uint32_t, const uint8_t *, uint64_t, uint64_t, uint8_t *, uint64_t, uint64_t, uint64_t, uint64_t);
static int watching;

static PyObject *s_drop, *s_copy;
static PyObject *byte_ints[256], *byte_mode; /* 0 to 255, and "L" */
enum { BYTE_STEP = 32 };
static int bytes_even; /* whether those ints lie side by side, BYTE_STEP bytes apart: an address then tells the value */
static int lasting;    /* whether they live for good, so that counting references to them is no use */
static ptrdiff_t at_items; /* where a tuple's items start (3.14 moved them), 0 while unknown */
#define ITEM(t, i) (at_items ? ((PyObject **)((char *)(t) + at_items))[i] : PyTuple_GetItem(t, i))
#define FAST(f) (PyCFunction)(void *)f, METH_FASTCALL, NULL

static inline Py_ssize_t tuple_size(PyObject *t) { return at_items ? ((Py_ssize_t *)t)[2] : PyTuple_Size(t); }

/* Asking Python for an int costs a call. Its value sits behind one word that tells the sign and the number of
 * 30-bit digits, and on some versions a flag on the ints Python keeps for good. Both are learnt here from examples;
 * if any doesn't fit, `one_digit` stays 0 and Python is asked. */
static int learn_ints(void) {
    static const long long yes[] = {1, 5, 255, 256, 257, 1234, 65536, (1 << 30) - 1}, no[] = {0, -1, -5, -1234, 1 << 30, 1LL << 33, -(1LL << 40), 1LL << 61};
    uint64_t kept = 0, fresh = 0;
    int good = 1;
    for (int pass = 0; pass < 2; pass++)
        for (int i = 0; i < 8; i++) {
            PyObject *a = PyLong_FromLongLong(yes[i]), *b = PyLong_FromLongLong(no[i]);
            if (!a || !b) return 0;
            if (!pass && yes[i] == 5) kept = WORD_AT(a, 2);
            if (!pass && yes[i] == 1234) fresh = WORD_AT(a, 2);
            if (pass) {
                uint64_t flag = kept ^ fresh;
                good &= (flag & (flag - 1)) == 0 && fresh != 0 && (WORD_AT(a, 2) & ~flag) == (fresh & ~flag) && ((uint32_t *)a)[6] == yes[i] &&
                        (WORD_AT(b, 2) & ~flag) != (fresh & ~flag);
            }
            Py_DecRef(a);
            Py_DecRef(b);
        }
    if (good) not_care = kept ^ fresh, one_digit = fresh & ~not_care;
    return 1;
}

/* False only when memory runs out. */
static int make_constants(void) {
    PyObject *t = PyTuple_New(2);
    if (!t) return 0;
    for (int i = 0; i < 256; i++)
        if (!(byte_ints[i] = PyLong_FromLong(i))) return 0;
    bytes_even = 1;
    for (int i = 0; i < 256; i++) bytes_even &= (uintptr_t)byte_ints[i] == (uintptr_t)byte_ints[0] + (uintptr_t)(i * BYTE_STEP);
    lasting = 1;
    for (int i = 0; i < 256; i++) {
        Py_ssize_t refs = byte_ints[i]->refs;
        Py_IncRef(byte_ints[i]);
        if (byte_ints[i]->refs != refs) lasting = 0, Py_DecRef(byte_ints[i]);
    }
    for (int i = 0; i < 2; i++) PyTuple_SetItem(t, i, keep(byte_ints[7 + i]));
    /* A tuple is the object head, its length, and on some versions its hash, before the items. */
    for (int at = 3; at <= 4; at++)
        if (((PyObject **)t)[at] == byte_ints[7]) {
            if ((at == 4 || ((PyObject **)t)[at + 1] == byte_ints[8]) && ((Py_ssize_t *)t)[2] == 2) at_items = at * (ptrdiff_t)sizeof(void *);
            break;
        }
    Py_DecRef(t);
    return learn_ints();
}

/* The Python methods that take over from C ones. */
enum { PY_RECT, PY_ELLIPSE, PY_LINES, PY_POINTS, PY_POLYGON, PY_GETPIXEL, PY_PUTPIXEL, PY_COPY, PY_WPTR, PY_CROP, PY_PASTE, PY_GETBBOX, PY_GETCOLORS, PY_SPLIT, PY_RESIZE, PY_INK, PY_COUNT };
static const char *const py_names[PY_COUNT] = {
    "py_draw_rectangle", "py_draw_ellipse", "py_draw_lines", "py_draw_points", "py_draw_polygon",
    "py_getpixel", "py_putpixel", "py_copy", "py_wptr", "py_crop", "py_paste", "py_getbbox", "py_getcolors", "py_split", "py_resize", "py_draw_ink"};
static PyObject *s_py[PY_COUNT];

static PyObject *by_python(PyObject *self, int name, PyObject *const *args, Py_ssize_t n) {
    PyObject *slow = PyObject_GetAttr(self, s_py[name]), *all = slow ? PyTuple_New(n) : NULL, *r = NULL;
    for (Py_ssize_t i = 0; all && i < n; i++) PyTuple_SetItem(all, i, keep(args[i]));
    if (all) r = PyObject_CallObject(slow, all);
    drop(&all);
    drop(&slow);
    return r;
}

/* -- pixel memory -------------------------------------------------------------------------------- */

/* A 64-byte aligned block. Freed blocks from 16 KB up wait in a pool: a fresh 8 MB allocation costs about
 * 2,000 page faults, which is more than most kernels take to run. The interpreter's lock guards all of it. */
typedef struct {
    PyObject head;
    uint8_t *ptr;
    void *raw;       /* what to free, or NULL when `owner` has the memory */
    PyObject *owner;
    PyObject *waiting; /* images that will read this later, see _core/view.py */
    Py_ssize_t nbytes, shares; /* shares: how many images point here */
    int slot;        /* place in the pool, 0 for small blocks */
    char stable;     /* 0 when someone else can write this memory */
    char leased;     /* `owner` is another block, which counts this one as a share */
    char blank;      /* 1: should read as zeros, but isn't cleared yet; 2: a thread is clearing it */
} Block;
typedef struct Spare { struct Spare *next; void *raw; } Spare; /* at the start of an unused block */
enum { POOLED = 1 << 14, SLOTS = 64 * 17, THREADS_PAY = 3 << 20 };
static struct { Spare *first; Py_ssize_t size; uint64_t used; } pool[SLOTS];
static Py_ssize_t held, pool_limit = 256 << 20;
static uint64_t ticks;
static PyObject *block_type, *core_type;

/* Sizes round up to one of 8 steps per power of two, so a block wastes at most 12.5%. */
static int slot_of(Py_ssize_t *n) {
    int bits = 64 - __builtin_clzll((unsigned long long)*n);
    Py_ssize_t step = (Py_ssize_t)1 << (bits - 4);
    *n = (*n + step - 1) & -step;
    bits = 64 - __builtin_clzll((unsigned long long)*n); /* it may have reached the next power */
    return bits * 17 + (int)(*n >> (bits - 4));
}

static int block_fill(Block *b, Py_ssize_t n, int zero) {
    Py_ssize_t size = n;
    if (n < 0 || n > (Py_ssize_t)1 << 48) return PyErr_NoMemory(), 0;
    b->nbytes = n;
    b->shares = b->stable = 1;
    if (n > POOLED) {
        b->slot = slot_of(&size);
        Spare *s = pool[b->slot].first;
        if (s) {
            pool[b->slot].first = s->next;
            held -= size;
            b->raw = s->raw;
            b->ptr = (uint8_t *)s;
        }
        b->blank = (char)zero;
    }
    if (!b->raw) {
        if (!(b->raw = PyMem_Malloc((size_t)size + 64))) return PyErr_NoMemory(), 0;
        b->ptr = (uint8_t *)(((uintptr_t)b->raw + 63) & ~(uintptr_t)63);
    }
    if (zero && !b->blank) __builtin_memset(b->ptr, 0, (size_t)n);
    return 1;
}

static Block *block_new(Py_ssize_t n, int zero) {
    Block *b = (Block *)PyType_GenericAlloc(block_type, 0);
    if (b && !block_fill(b, n, zero)) drop((PyObject **)&b);
    return b;
}

static PyObject *block_make(PyObject *type, PyObject *args, PyObject *kw) {
    static char *names[] = {"nbytes", "zero", NULL};
    Py_ssize_t n;
    int zero = 0;
    (void)type;
    if (!PyArg_ParseTupleAndKeywords(args, kw, "n|p", names, &n, &zero)) return NULL;
    return (PyObject *)block_new(n, zero);
}

static uint8_t *block_ptr(Block *b) {
    while (b->blank) {
        if (b->blank == 2) { /* let the other thread finish */
            PyEval_RestoreThread(PyEval_SaveThread());
            continue;
        }
        b->blank = 2;
        if (b->nbytes < THREADS_PAY) __builtin_memset(b->ptr, 0, (size_t)b->nbytes);
        else {
            void *state = PyEval_SaveThread();
            uint64_t n = (uint64_t)b->nbytes, rest = n % 4096;
            fill(0, 1, 0, NULL, 0, 0, b->ptr, n, 4096, 4096, n / 4096);
            __builtin_memset(b->ptr + n - rest, 0, rest);
            PyEval_RestoreThread(state);
        }
        b->blank = 0;
    }
    return b->ptr;
}

static void spare(int slot, Py_ssize_t size, void *raw, uint8_t *ptr) {
    /* Sizes nobody asked for in a while make room. Otherwise a program that moves on to other pictures
       would never get to reuse memory again. */
    while (held + size > pool_limit) {
        int oldest = -1;
        for (int i = 0; i < SLOTS; i++)
            if (pool[i].first && (oldest < 0 || pool[i].used < pool[oldest].used)) oldest = i;
        if (oldest < 0) break;
        Spare *s = pool[oldest].first;
        pool[oldest].first = s->next;
        held -= pool[oldest].size;
        PyMem_Free(s->raw);
    }
    Spare *s = (Spare *)ptr;
    s->raw = raw;
    s->next = pool[slot].first;
    pool[slot].first = s;
    pool[slot].size = size;
    pool[slot].used = ++ticks;
    held += size;
}

static void block_free(PyObject *self) {
    Block *b = (Block *)self;
    if (b->raw) {
        Py_ssize_t size = b->nbytes;
        if (b->slot) slot_of(&size);
        if (b->slot && size <= pool_limit) spare(b->slot, size, b->raw, b->ptr);
        else PyMem_Free(b->raw);
    }
    if (b->leased) ((Block *)b->owner)->shares--;
    drop(&b->owner);
    drop(&b->waiting);
    free_object(self);
}

static PyObject *pool_clear(PyObject *self, PyObject *none) {
    (void)self, (void)none;
    for (int i = 0; i < SLOTS; i++)
        while (pool[i].first) {
            Spare *s = pool[i].first;
            pool[i].first = s->next;
            PyMem_Free(s->raw);
        }
    held = 0;
    return keep(NONE);
}
static PyObject *pool_held(PyObject *self, PyObject *none) { return (void)self, (void)none, PyLong_FromLongLong(held); }

static PyObject *block_get_ptr(PyObject *self, void *x) {
    return (void)x, PyLong_FromUnsignedLongLong((uintptr_t)block_ptr((Block *)self));
}
static PyObject *block_unread(PyObject *self, PyObject *none) {
    Block *b = (Block *)self;
    (void)none;
    if (b->blank == 1) b->blank = 0;
    return PyLong_FromUnsignedLongLong((uintptr_t)block_ptr(b));
}

static PyObject *block_over(uint8_t *ptr, Py_ssize_t n, PyObject *owner) {
    Block *b = (Block *)PyType_GenericAlloc(block_type, 0);
    if (!b) return NULL;
    b->ptr = ptr;
    b->nbytes = n;
    b->shares = 2;
    b->owner = keep(owner);
    return (PyObject *)b;
}
static PyObject *block_borrowed(PyObject *type, PyObject *args) {
    unsigned long long ptr;
    Py_ssize_t n;
    PyObject *owner;
    (void)type;
    if (!PyArg_ParseTuple(args, "KnO", &ptr, &n, &owner)) return NULL;
    return block_over((uint8_t *)(uintptr_t)ptr, n, owner);
}
static Block *part_of(Block *b, Py_ssize_t at, Py_ssize_t n) {
    Block *part = (Block *)block_over(block_ptr(b) + at, n, (PyObject *)b);
    if (!part) return NULL;
    b->shares++;
    part->leased = part->stable = 1;
    return part;
}
static PyObject *block_part(PyObject *self, PyObject *args) {
    Py_ssize_t at, n;
    if (!PyArg_ParseTuple(args, "nn", &at, &n)) return NULL;
    return (PyObject *)part_of((Block *)self, at, n);
}

static PyMethodDef block_methods[] = {
    {"unread", block_unread, METH_NOARGS, "`ptr` for a caller that writes every byte before anyone reads."},
    {"borrowed", block_borrowed, METH_VARARGS | METH_CLASS, "Wraps memory someone else owns; `owner` keeps it alive."},
    {"part", block_part, METH_VARARGS, "A window onto this buffer. Whoever writes first gets their own copy."}, {0}};
static PyMemberDef block_members[] = {
    {"nbytes", M_SIZE, offsetof(Block, nbytes), READ_ONLY, NULL}, {"shares", M_SIZE, offsetof(Block, shares), 0, NULL},
    {"stable", M_BOOL, offsetof(Block, stable), 0, NULL}, {"waiting", M_OBJECT, offsetof(Block, waiting), 0, NULL}, {0}};
/* Something may be hung on a block that has none; a borrowed one's owner stays. */
static PyObject *block_get_owner(PyObject *self, void *x) {
    Block *b = (Block *)self;
    return (void)x, keep(b->owner ? b->owner : NONE);
}
static int block_set_owner(PyObject *self, PyObject *v, void *x) {
    Block *b = (Block *)self;
    (void)x;
    if (!v || b->owner) return PyErr_SetString(PyExc_ValueError, "this buffer has an owner"), -1;
    b->owner = keep(v);
    return 0;
}
static PyGetSetDef block_getset[] = {
    {"ptr", block_get_ptr, NULL, NULL, NULL}, {"owner", block_get_owner, block_set_owner, NULL, NULL}, {0}};
static PyType_Slot block_slots[] = {
    {TP_NEW, block_make}, {TP_DEALLOC, block_free}, {TP_METHODS, block_methods}, {TP_MEMBERS, block_members},
    {TP_GETSET, block_getset}, {0, 0}};
static PyType_Spec block_spec = {"turboimg.Buffer", sizeof(Block), 0, 0, block_slots};

/* -- images ------------------------------------------------------------------------------------- */

/* The base of `ImagingCore`. While work is put off, `plan` is set and `buf` is empty; reading `buf` does it. */
typedef struct {
    PyObject head;
    PyObject *mode, *size, *palette, *plan, *cells, *layout, *cview;
    Block *buf;
    long long xsize, ysize, linesize;
    int type, bands, pixelsize, readonly;
    const Mode *seen; /* what `mode` last meant */
} Core;

static int is_core(PyObject *o) {
    for (PyObject *t = o->type; t; t = PyType_GetSlot(t, 48 /* tp_base */))
        if (t == core_type) return 1;
    return 0;
}

static const Mode *find_mode(PyObject *name) {
    for (int i = 0; i < mode_count; i++)
        if (modes[i].name == name) return modes + i;
    for (int i = 0; i < mode_count; i++)
        if (PyObject_RichCompareBool(modes[i].name, name, 2 /* == */) == 1) return modes + i;
    PyErr_Clear();
    return NULL;
}
static inline const Mode *mode_of(Core *c) {
    if (c->seen && c->seen->name == c->mode) return c->seen;
    return c->seen = c->mode ? find_mode(c->mode) : NULL;
}

static int two_ints(PyObject *t, long long *x, long long *y) {
    int a = 0, b = 0;
    if (!IS(t, PyTuple_Type) || tuple_size(t) != 2 || !IS(ITEM(t, 0), PyLong_Type) || !IS(ITEM(t, 1), PyLong_Type)) return 0;
    *x = PyLong_AsLongLongAndOverflow(ITEM(t, 0), &a);
    *y = PyLong_AsLongLongAndOverflow(ITEM(t, 1), &b);
    if (a > 0) *x = INT64_MAX;
    if (b > 0) *y = INT64_MAX;
    if (a < 0) *x = -1;
    if (b < 0) *y = -1;
    return 1;
}

/* Fills in a new image. `buf` is a share the caller already counted, or NULL for memory of its own. */
static int core_fill(Core *c, PyObject *mode, PyObject *size, int zero, PyObject *buf, PyObject *plan) {
    const Mode *m = find_mode(mode);
    long long x, y, n;
    if (!m) return PyErr_SetString(PyExc_ValueError, "unrecognized image mode"), 0;
    if (two_ints(size, &x, &y)) c->size = keep(size);
    else {
        c->size = PyObject_CallFunctionObjArgs(plain_size, size, NULL);
        if (!c->size || !two_ints(c->size, &x, &y)) return 0;
    }
    if (x < 0 || y < 0) return PyErr_SetString(PyExc_ValueError, "bad image size"), 0;
    if (x > 2147483647 / 4 - 1 || __builtin_mul_overflow(x * m->pixelsize, y, &n)) return PyErr_NoMemory(), 0;
    c->mode = keep(m->name);
    c->seen = m;
    c->type = m->type;
    c->bands = m->bands;
    c->pixelsize = m->pixelsize;
    c->xsize = x;
    c->ysize = y;
    c->linesize = x * m->pixelsize;
    c->palette = m->palette ? PyObject_CallFunctionObjArgs(make_palette, NULL) : keep(NONE);
    if (!c->palette) return 0;
    c->cells = keep(NONE);
    if (!plan && !buf && !(c->buf = block_new((Py_ssize_t)n, zero))) return 0;
    if (buf) c->buf = (Block *)keep(buf);
    c->plan = keep(plan ? plan : NONE);
    if (!watching) c->layout = keep(NONE);
    else {
        PyObject *a = PyLong_FromLongLong(c->linesize), *b = PyLong_FromLongLong(y);
        c->layout = a && b ? PyObject_CallFunctionObjArgs(describe_layout, a, b, NULL) : NULL;
        drop(&a);
        drop(&b);
        if (!c->layout) return 0;
    }
    return 1;
}

static int core_init(PyObject *self, PyObject *args, PyObject *kw) {
    static char *names[] = {"mode", "size", "zero", "buf", "plan", NULL};
    PyObject *mode, *size, *buf = NULL, *plan = NULL;
    int zero = 1;
    Core *c = (Core *)self;
    if (!PyArg_ParseTupleAndKeywords(args, kw, "OO|pOO", names, &mode, &size, &zero, &buf, &plan)) return -1;
    if (c->mode) return PyErr_SetString(PyExc_TypeError, "this image is already set up"), -1;
    if (buf == NONE) buf = NULL;
    if (plan == NONE) plan = NULL;
    if (buf && buf->type != block_type) return PyErr_SetString(PyExc_TypeError, "expected a Buffer"), -1;
    return core_fill(c, mode, size, zero, buf, plan) ? 0 : -1;
}

static int core_clear(PyObject *self) {
    Core *c = (Core *)self;
    PyObject **all[] = {&c->mode, &c->size, &c->palette, &c->plan, &c->cells, &c->layout, &c->cview, (PyObject **)&c->buf};
    if (c->plan && c->plan != NONE) {
        PyObject *kind, *value, *trace, *plan = c->plan;
        c->plan = NULL;
        PyErr_Fetch(&kind, &value, &trace);
        PyObject *r = PyObject_CallMethodObjArgs(plan, s_drop, NULL);
        drop(&r);
        Py_DecRef(plan);
        PyErr_Restore(kind, value, trace);
    } else if (c->buf) c->buf->shares--;
    for (unsigned i = 0; i < sizeof all / sizeof *all; i++) drop(all[i]);
    return 0;
}
static void core_free(PyObject *self) {
    PyObject_GC_UnTrack(self);
    core_clear(self);
    free_object(self);
}
static int core_traverse(PyObject *self, int (*visit)(PyObject *, void *), void *arg) {
    Core *c = (Core *)self;
    PyObject *all[] = {self->type, c->palette, c->plan, c->cells, c->layout, c->cview, (PyObject *)c->buf};
    for (unsigned i = 0; i < sizeof all / sizeof *all; i++) {
        int r = all[i] ? visit(all[i], arg) : 0;
        if (r) return r;
    }
    return 0;
}

static PyObject *core_buf(PyObject *self, void *x) {
    Core *c = (Core *)self;
    (void)x;
    if (c->buf) return keep((PyObject *)c->buf);
    if (c->plan && c->plan != NONE) return PyObject_CallFunctionObjArgs(run_plan, self, NULL);
    PyErr_SetString(PyExc_AttributeError, "this image has no pixels");
    return NULL;
}
static int core_set_buf(PyObject *self, PyObject *v, void *x) {
    Core *c = (Core *)self;
    (void)x;
    if (v && v->type != block_type) return PyErr_SetString(PyExc_TypeError, "expected a Buffer"), -1;
    PyObject *old = (PyObject *)c->buf;
    c->buf = v ? (Block *)keep(v) : NULL;
    drop(&old);
    return 0;
}

static PyObject *core_wptr(PyObject *self, PyObject *none) {
    Core *c = (Core *)self;
    (void)none;
    if (!c->buf) return by_python(self, PY_WPTR, NULL, 0);
    if (c->buf->shares != 1) { /* leave the others the old pixels */
        Block *old = c->buf;
        if ((old->waiting && old->waiting != NONE) || (c->cells && c->cells != NONE) || c->linesize * c->ysize != old->nbytes || old->nbytes >= THREADS_PAY)
            return by_python(self, PY_WPTR, NULL, 0);
        Block *new = block_new(old->nbytes, 0);
        if (!new) return NULL;
        __builtin_memcpy(new->ptr, block_ptr(old), (size_t)old->nbytes);
        old->shares--;
        c->buf = new;
        Py_DecRef((PyObject *)old);
    }
    return PyLong_FromUnsignedLongLong((uintptr_t)block_ptr(c->buf));
}
/* Does whatever work has been put off. */
static PyObject *core_force(PyObject *self, PyObject *none) {
    PyObject *b = core_buf(self, none);
    if (!b) return NULL;
    block_ptr((Block *)b);
    Py_DecRef(b);
    return keep(NONE);
}
static PyObject *core_rptr(PyObject *self, void *x) {
    Block *b = (Block *)core_buf(self, x);
    if (!b) return NULL;
    PyObject *r = PyLong_FromUnsignedLongLong((uintptr_t)block_ptr(b));
    Py_DecRef((PyObject *)b);
    return r;
}
static PyObject *core_nbytes(PyObject *self, void *x) {
    return (void)x, PyLong_FromLongLong(((Core *)self)->linesize * ((Core *)self)->ysize);
}

static PyObject *core_like(PyObject *self, PyObject *args, PyObject *kw) {
    static char *names[] = {"mode", "size", NULL};
    PyObject *mode = NULL, *size = NULL;
    Core *c = (Core *)self;
    if ((kw || tuple_size(args)) && !PyArg_ParseTupleAndKeywords(args, kw, "|OO", names, &mode, &size)) return NULL;
    PyObject *new = PyType_GenericAlloc(self->type, 0);
    if (new && !core_fill((Core *)new, mode && mode != NONE ? mode : c->mode, size && size != NONE ? size : c->size, 0, NULL, NULL)) drop(&new);
    return new;
}

static PyObject *core_copy(PyObject *self, PyObject *none) {
    Core *c = (Core *)self;
    (void)none;
    PyObject *buf = core_buf(self, NULL), *new;
    if (!buf) return NULL;
    if (!((Block *)buf)->stable) { /* someone else's memory can change under us */
        Py_DecRef(buf);
        return by_python(self, PY_COPY, NULL, 0);
    }
    if ((new = PyType_GenericAlloc(self->type, 0))) {
        ((Block *)buf)->shares++;
        if (!core_fill((Core *)new, c->mode, c->size, 0, buf, NULL)) {
            if (!((Core *)new)->buf) ((Block *)buf)->shares--;
            drop(&new);
        } else if (c->palette != NONE) {
            PyObject *p = PyObject_CallMethodObjArgs(c->palette, s_copy, NULL);
            if (p) drop(&((Core *)new)->palette), ((Core *)new)->palette = p;
            else drop(&new);
        }
    }
    Py_DecRef(buf);
    return new;
}

static PyMemberDef core_members[] = {
#define OBJECT(name) {#name, M_OBJECT, offsetof(Core, name), 0, NULL}
#define NUMBER(name, kind) {#name, kind, offsetof(Core, name), 0, NULL}
    OBJECT(mode), OBJECT(size), OBJECT(palette), OBJECT(plan), OBJECT(cells), OBJECT(layout), OBJECT(cview),
    NUMBER(xsize, M_LONGLONG), NUMBER(ysize, M_LONGLONG), NUMBER(linesize, M_LONGLONG), NUMBER(type, M_INT),
    NUMBER(bands, M_INT), NUMBER(pixelsize, M_INT), NUMBER(readonly, M_INT), {0}};
static PyGetSetDef core_getset[] = {
    {"buf", core_buf, core_set_buf, NULL, NULL}, {"rptr", core_rptr, NULL, NULL, NULL}, {"nbytes", core_nbytes, NULL, NULL, NULL}, {0}};

/* images(modes, palette maker, plan runner, layout describer, size reader, address of ti_fill, pool limit) */
static PyObject *images(PyObject *self, PyObject *args) {
    PyObject *table, *fn[4];
    unsigned long long address;
    (void)self;
    if (!PyArg_ParseTuple(args, "OOOOOKn", &table, fn, fn + 1, fn + 2, fn + 3, &address, &pool_limit)) return NULL;
    make_palette = keep(fn[0]);
    run_plan = keep(fn[1]);
    describe_layout = keep(fn[2]);
    plain_size = keep(fn[3]);
    *(void **)&fill = (void *)(uintptr_t)address;
    mode_count = 0;
    for (Py_ssize_t i = 0; i < tuple_size(table) && i < 32; i++) {
        Mode *m = modes + mode_count;
        int swapped;
        if (!PyArg_ParseTuple(PyTuple_GetItem(table, i), "Oiiiipp", &m->name, &m->type, &m->bands, &m->pixelsize, &swapped, &m->palette, &m->alpha)) return NULL;
        Py_IncRef(m->name);
        m->kind = swapped ? 0 : m->type == 0 ? m->bands : m->type == 1 ? INT : m->type == 2 ? REAL : WORD;
        mode_count++;
    }
    byte_mode = modes[1].name; /* "L" */
    return keep(NONE);
}
static PyObject *watch(PyObject *self, PyObject *on) {
    (void)self;
    watching = on != NONE && PyObject_RichCompareBool(on, byte_ints[0], 3 /* != */) == 1;
    return keep(NONE);
}
