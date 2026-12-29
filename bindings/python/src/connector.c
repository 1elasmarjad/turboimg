/* An optional fast lane between Python and the engine. It holds no image logic.
 *
 * ctypes needs about 300 ns to make a call; this needs about 40, which decides who wins on small
 * shapes and single pixels. Everything works without it, through ctypes.
 *
 *   setup(type of ctypes array types, type of byref(), convert) -> call once; convert(object) gives an address
 *   bind(address, kinds, returns_u64, release_gil) -> callable taking what ctypes would take
 *   capsule(address, im)                           -> a "Pillow Imaging" capsule that keeps `im` alive
 *   access(slow_get, slow_set)                     what `im.pixel_access()`, so `Image.load()`, falls back on
 *   Pixels(address, count, kind, holder)           -> what `iter(image)` returns
 *   store(items, address, count, bands)            -> how many leading items it could write
 *   Pen                                            -> the base of `ImagingDraw`, for plain arguments
 *   coords(list)                                   -> coordinates as packed doubles
 *   Buffer, Core                                   -> pixel memory and the image object, see images.h
 *   fill                                           -> `core.fill`, see small.h */
#include "python_abi.h"

/* A plain int that fits 32 bits. Anything else (bool, subclass, too big) goes the slow way. */
static uint64_t one_digit = 0, not_care; /* the word before the digits of an int from 1 to 2^30 - 1, or 0 while unknown */
#define WORD_AT(o, i) (((const uint64_t *)(o))[i])
static inline int small_int(PyObject *o, int64_t *out) {
    int over;
    if (!IS(o, PyLong_Type)) return 0;
    if ((WORD_AT(o, 2) & ~not_care) == one_digit && one_digit) return *out = ((const uint32_t *)o)[6], 1;
    *out = PyLong_AsLongLongAndOverflow(o, &over);
    return !over && *out >= INT32_MIN && *out <= INT32_MAX;
}

/* -- engine calls ---------------------------------------------------------------------------- */

typedef uint64_t (*Engine)(uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t,
                           uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t,
                           uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t);
enum { MAX_ARGS = 24, WHOLE = 'i', SINGLE = 'f', DOUBLE = 'd' };
struct bound { Engine fn; int count, wide, release, floats; char kinds[MAX_ARGS]; };
static PyObject *array_meta, *ref_type, *convert, *s_obj;

/* A ctypes array is its memory, and byref(x) is x's; we never pass byref() an offset. Pointers and the
 * rest are left to ctypes itself. */
static int address_of(PyObject *o, uint64_t *out) {
    void *p;
    Py_ssize_t n;
    if (o->type->type == array_meta) {
        if (PyObject_AsWriteBuffer(o, &p, &n) < 0) return 0;
        *out = (uint64_t)(uintptr_t)p;
        return 1;
    }
    if (o->type == ref_type) {
        PyObject *x = PyObject_GetAttr(o, s_obj); /* `o` keeps it alive */
        int ok = x && PyObject_AsWriteBuffer(x, &p, &n) >= 0;
        drop(&x);
        *out = ok ? (uint64_t)(uintptr_t)p : 0;
        return ok;
    }
    PyObject *v = PyObject_CallFunctionObjArgs(convert, o, NULL);
    if (!v) return 0;
    *out = PyLong_AsUnsignedLongLongMask(v);
    Py_DecRef(v);
    return !(*out == (uint64_t)-1 && PyErr_Occurred());
}

static PyObject *setup(PyObject *self, PyObject *args) {
    (void)self;
    if (!PyArg_ParseTuple(args, "OOO", &array_meta, &ref_type, &convert)) return NULL;
    s_obj = PyUnicode_InternFromString("_obj");
    Py_IncRef(array_meta);
    Py_IncRef(ref_type);
    Py_IncRef(convert);
    return keep(NONE);
}

/* look(memoryview) -> (address, bytes). The caller holds the view, and the view holds the memory. */
static PyObject *look(PyObject *self, PyObject *view) {
    const void *p;
    Py_ssize_t n;
    (void)self;
    if (PyObject_AsReadBuffer(view, &p, &n) < 0) return NULL;
    PyObject *t = PyTuple_New(2);
    if (!t) return NULL;
    PyTuple_SetItem(t, 0, PyLong_FromUnsignedLongLong((uintptr_t)p));
    PyTuple_SetItem(t, 1, PyLong_FromLongLong(n));
    return t;
}

static int whole_arg(PyObject *o, uint64_t *out) {
    if (IS(o, PyLong_Type)) return *out = PyLong_AsUnsignedLongLongMask(o), 1;
    if (o == &_Py_NoneStruct) return *out = 0, 1;
    if (IS(o, PyBytes_Type)) return *out = (uint64_t)(uintptr_t)PyBytes_AsString(o), 1;
    if (IS(o, PyByteArray_Type)) return *out = (uint64_t)(uintptr_t)PyByteArray_AsString(o), 1;
    return address_of(o, out);
}

static double as_register(uint64_t bits) {
    double d;
    __builtin_memcpy(&d, &bits, 8);
    return d;
}

/* The same with floating point among the arguments. A float travels in the low half of its slot. */
static PyObject *call_mixed(const struct bound *b, PyObject *const *args, Py_ssize_t n) {
    uint64_t a[MAX_ARGS] = {0}, r;
    if (n != b->count) return PyErr_SetString(PyExc_TypeError, "wrong number of arguments to an engine function"), NULL;
    for (Py_ssize_t i = 0; i < n; i++) {
        if (b->kinds[i] == WHOLE) {
            if (!whole_arg(args[i], a + i)) return NULL;
            continue;
        }
        double d = PyFloat_AsDouble(args[i]);
        float f = (float)d;
        if (d == -1.0 && PyErr_Occurred()) return NULL;
        if (b->kinds[i] == DOUBLE) __builtin_memcpy(a + i, &d, 8);
        else __builtin_memcpy(a + i, &f, 4);
    }
    void *state = b->release ? PyEval_SaveThread() : NULL;
#ifdef _WIN32
    /* The first four arguments sit in the integer or the vector register of their position, the rest on the stack. */
#define REST a[4], a[5], a[6], a[7], a[8], a[9], a[10], a[11], a[12], a[13], a[14], a[15], a[16], a[17], a[18], a[19], a[20], a[21], a[22], a[23]
#define U uint64_t
#define CASE(m, A, B, C, D, w, x, y, z) \
    case m: r = ((U (*)(A, B, C, D, U, U, U, U, U, U, U, U, U, U, U, U, U, U, U, U, U, U, U, U))(void (*)(void))b->fn)(w, x, y, z, REST); break;
#define I(i) a[i]
#define V(i) as_register(a[i])
#define PAIR(m, A, B, w, x) CASE(m, A, B, U, U, w, x, I(2), I(3)) CASE(m + 4, A, B, double, U, w, x, V(2), I(3)) \
    CASE(m + 8, A, B, U, double, w, x, I(2), V(3)) CASE(m + 12, A, B, double, double, w, x, V(2), V(3))
    int where = 0;
    for (int i = 0; i < 4 && i < b->count; i++) where |= (b->kinds[i] != WHOLE) << i;
    switch (where) {
        PAIR(0, U, U, I(0), I(1)) PAIR(1, double, U, V(0), I(1)) PAIR(2, U, double, I(0), V(1)) PAIR(3, double, double, V(0), V(1))
        default: r = 0;
    }
#else
    /* System V counts each sort by itself: six integers and eight floats go in registers, other integers on the stack. */
    uint64_t w[MAX_ARGS] = {0};
    double v[8] = {0};
    int nw = 0, nv = 0;
    for (int i = 0; i < b->count; i++)
        if (b->kinds[i] == WHOLE) w[nw++] = a[i];
        else v[nv++] = as_register(a[i]);
    r = ((uint64_t(*)(uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, double, double, double, double, double, double, double, double,
                      uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t,
                      uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t))(void (*)(void))b->fn)(
        w[0], w[1], w[2], w[3], w[4], w[5], v[0], v[1], v[2], v[3], v[4], v[5], v[6], v[7], w[6], w[7], w[8], w[9], w[10], w[11], w[12],
        w[13], w[14], w[15], w[16], w[17], w[18], w[19], w[20], w[21], w[22], w[23]);
#endif
    if (b->release) PyEval_RestoreThread(state);
    return b->wide ? PyLong_FromUnsignedLongLong(r) : PyLong_FromLong((int32_t)r);
}

static PyObject *call(PyObject *self, PyObject *const *args, Py_ssize_t n) {
    struct bound b = *(struct bound *)PyBytes_AsString(self);
    uint64_t a[MAX_ARGS] = {0};
    if (b.floats) return call_mixed(&b, args, n);
    if (n != b.count) {
        PyErr_SetString(PyExc_TypeError, "wrong number of arguments to an engine function");
        return NULL;
    }
    for (Py_ssize_t i = 0; i < n; i++)
        if (!whole_arg(args[i], a + i)) return NULL;
    void *state = b.release ? PyEval_SaveThread() : NULL;
    /* Every argument is an integer or a pointer, so each takes one 8-byte slot in both the System V
       and the Windows convention, and the callee ignores the ones it doesn't have. */
    uint64_t r = b.count <= 6
        ? ((uint64_t(*)(uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t))(void (*)(void))b.fn)(a[0], a[1], a[2], a[3], a[4], a[5])
        : b.fn(a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7], a[8], a[9], a[10], a[11], a[12], a[13], a[14], a[15],
               a[16], a[17], a[18], a[19], a[20], a[21], a[22], a[23]);
    if (b.release) PyEval_RestoreThread(state);
    return b.wide ? PyLong_FromUnsignedLongLong(r) : PyLong_FromLong((int32_t)r);
}
static PyMethodDef call_def = {"engine_call", (PyCFunction)(void *)call, METH_FASTCALL, NULL};

static PyObject *bind(PyObject *self, PyObject *args) {
    struct bound b = {0};
    unsigned long long address;
    const char *kinds;
    (void)self;
    if (!PyArg_ParseTuple(args, "Ksii", &address, &kinds, &b.wide, &b.release)) return NULL;
    for (; kinds[b.count] && b.count < MAX_ARGS; b.count++) b.floats += (b.kinds[b.count] = kinds[b.count]) != WHOLE;
    if (!address || kinds[b.count] || b.floats > 8) {
        PyErr_SetString(PyExc_ValueError, "can't bind this engine function");
        return NULL;
    }
    b.fn = (Engine)(uintptr_t)address;
    PyObject *state = PyBytes_FromStringAndSize((const char *)&b, sizeof b);
    if (!state) return NULL;
    PyObject *f = PyCFunction_NewEx(&call_def, state, NULL);
    Py_DecRef(state);
    return f;
}

/* -- C's view of an image --------------------------------------------------------------------- */

static void let_go(PyObject *capsule) { Py_DecRef(PyCapsule_GetContext(capsule)); }

static PyObject *capsule(PyObject *self, PyObject *args) {
    unsigned long long address;
    PyObject *im;
    (void)self;
    if (!PyArg_ParseTuple(args, "KO", &address, &im)) return NULL;
    PyObject *c = PyCapsule_New((void *)(uintptr_t)address, "Pillow Imaging", let_go);
    if (!c) return NULL;
    Py_IncRef(im);
    PyCapsule_SetContext(c, im);
    return c;
}

/* -- single pixels --------------------------------------------------------------------------- */

#include "images.h"
#include "small.h"
#include "read.h"
#include "arrow.h"

typedef struct {
    PyObject head;
    PyObject *im;
    int readonly;
} Access;
static PyObject *access_type, *slow_get, *slow_set;

/* Pixel (x, y) of an image, or NULL for whatever Python should look at: odd coordinates, a big-endian
 * image, memory that others share and that is about to be written. */
static uint8_t *locate(Core *c, PyObject *xy, int writing, int *kind) {
    int64_t x, y;
    const Mode *m = mode_of(c);
    Block *b = c->buf;
    if (!b || !m || !m->kind || (writing && b->shares != 1)) return NULL;
    if (!IS(xy, PyTuple_Type) || tuple_size(xy) != 2) return NULL;
    if (!small_int(ITEM(xy, 0), &x) || !small_int(ITEM(xy, 1), &y)) return NULL;
    if (x < 0) x += c->xsize;
    if (y < 0) y += c->ysize;
    if (x < 0 || y < 0 || x >= c->xsize || y >= c->ysize) return NULL;
    *kind = m->kind;
    uint8_t *base = block_ptr(b);
    return base ? base + y * c->linesize + x * c->pixelsize : NULL;
}

static PyObject *bytes_tuple(const uint8_t *p, const uint8_t *at, int n) {
    PyObject *t = PyTuple_New(n);
    for (int i = 0; t && i < n; i++) {
        PyObject *v = byte_ints[p[at[i]]];
        Py_IncRef(v);
        if (at_items) ((PyObject **)((char *)t + at_items))[i] = v; /* a new tuple's items are empty */
        else PyTuple_SetItem(t, i, v);
    }
    return t;
}

static PyObject *read_pixel(const uint8_t *p, int kind) {
    static const uint8_t in_order[4] = {0, 1, 2, 3}, two[2] = {0, 3};
    switch (kind) {
        case ONE: return keep(byte_ints[*p]);
        case TWO: return bytes_tuple(p, two, 2);
        case THREE: return bytes_tuple(p, in_order, 3);
        case FOUR: return bytes_tuple(p, in_order, 4);
        case WORD: return PyLong_FromLong(p[0] | p[1] << 8);
        case INT: return PyLong_FromLong(*(int32_t *)p);
        default: return PyFloat_FromDouble(*(float *)p);
    }
}

static PyObject *access_get(PyObject *self, PyObject *xy) {
    Access *a = (Access *)self;
    int kind;
    uint8_t *p = locate((Core *)a->im, xy, 0, &kind);
    return p ? read_pixel(p, kind) : PyObject_CallFunctionObjArgs(slow_get, a->im, xy, NULL);
}

static inline uint8_t clip(int64_t v) { return v < 0 ? 0 : v > 255 ? 255 : (uint8_t)v; }

/* Writes `color` the way Pillow's getink does for its common shapes. 0 means "not one of those". */
static int put(uint8_t *p, int kind, PyObject *color) {
    int64_t v[4];
    if (kind == REAL) {
        if (!IS(color, PyFloat_Type)) return 0;
        *(float *)p = (float)PyFloat_AsDouble(color);
        return 1;
    }
    if (kind == ONE || kind == INT || kind == WORD) {
        if (!small_int(color, v)) return 0;
        if (kind == ONE) *p = clip(v[0]);
        else if (kind == INT) *(int32_t *)p = (int32_t)v[0];
        else p[0] = (uint8_t)v[0], p[1] = (uint8_t)(v[0] >> 8);
        return 1;
    }
    if (!IS(color, PyTuple_Type)) return 0;
    Py_ssize_t n = tuple_size(color);
    if (kind == TWO ? n != 2 : n != 3 && n != 4) return 0;
    for (Py_ssize_t i = 0; i < n; i++)
        if (!small_int(ITEM(color, i), v + i)) return 0;
    if (kind == TWO) p[0] = p[1] = p[2] = clip(v[0]), p[3] = clip(v[1]);
    else p[0] = clip(v[0]), p[1] = clip(v[1]), p[2] = clip(v[2]), p[3] = n == 4 ? clip(v[3]) : 255;
    return 1;
}

static int access_set(PyObject *self, PyObject *xy, PyObject *color) {
    Access *a = (Access *)self;
    if (a->readonly || !color) {
        PyErr_SetString(a->readonly ? PyExc_ValueError : PyExc_TypeError, a->readonly ? "image is readonly" : "can't delete a pixel");
        return -1;
    }
    int kind;
    uint8_t *p = locate((Core *)a->im, xy, 1, &kind);
    if (p && put(p, kind, color)) return 0;
    PyObject *r = PyObject_CallFunctionObjArgs(slow_set, a->im, xy, color, NULL);
    if (!r) return -1;
    Py_DecRef(r);
    return 0;
}

/* `Core.getpixel` and `Core.putpixel`: the same for one call. The rest is `py_getpixel`'s to do or refuse. */
static PyObject *core_getpixel(PyObject *self, PyObject *const *args, Py_ssize_t n) {
    int kind;
    uint8_t *p = n == 1 ? locate((Core *)self, args[0], 0, &kind) : NULL;
    return p ? read_pixel(p, kind) : by_python(self, PY_GETPIXEL, args, n);
}
static PyObject *core_putpixel(PyObject *self, PyObject *const *args, Py_ssize_t n) {
    int kind;
    uint8_t *p = n == 2 ? locate((Core *)self, args[0], 1, &kind) : NULL;
    return p && put(p, kind, args[1]) ? keep(NONE) : by_python(self, PY_PUTPIXEL, args, n);
}

/* pixel_access(readonly=0): `Image.load` makes one for nearly every operation. */
static PyObject *core_pixel_access(PyObject *self, PyObject *const *args, Py_ssize_t n) {
    int64_t readonly = 0;
    if (n > 1) return PyErr_SetString(PyExc_TypeError, "pixel_access() takes at most 1 argument"), NULL;
    if (n && args[0] == &_Py_TrueStruct) readonly = 1;
    else if (n && args[0] != &_Py_FalseStruct && !small_int(args[0], &readonly))
        return PyErr_SetString(PyExc_TypeError, "an integer is required"), NULL;
    Access *a = (Access *)PyType_GenericAlloc(access_type, 0);
    if (!a) return NULL;
    a->im = keep(self);
    a->readonly = readonly != 0;
    return (PyObject *)a;
}

/* access(get, set): what reads and writes a pixel when C can't. */
static PyObject *access(PyObject *self, PyObject *args) {
    (void)self;
    if (!PyArg_ParseTuple(args, "OO", &slow_get, &slow_set)) return NULL;
    Py_IncRef(slow_get);
    Py_IncRef(slow_set);
    return keep(NONE);
}

static void access_free(PyObject *self) {
    Access *a = (Access *)self;
    drop(&a->im);
    free_object(self);
}

/* -- many pixels ----------------------------------------------------------------------------- */

/* What `iter(image)` returns. Pictures repeat colours, and equal ones can share a tuple: a small table of
 * recent tuples, placed by colour, saves making most of them. Where a trial, once it is warm, finds few, it goes again. */
enum { RECENT = 1 << 14, TRIAL = 4096 };
typedef struct { PyObject *made; uint32_t word; } Made;
typedef struct {
    PyObject head;
    PyObject *hold; /* keeps the memory as it is */
    const uint8_t *px;
    Py_ssize_t at, count;
    int kind, step, hits;
    Made *recent;
} Pixels;

static PyObject *pixels_new(PyObject *type, PyObject *args, PyObject *kw) {
    unsigned long long px;
    Py_ssize_t count;
    int kind;
    PyObject *hold;
    (void)kw;
    if (!PyArg_ParseTuple(args, "KniO", &px, &count, &kind, &hold)) return NULL;
    if (kind < ONE || kind > REAL) return PyErr_SetString(PyExc_ValueError, "no such pixel kind"), NULL;
    Pixels *p = (Pixels *)PyType_GenericAlloc(type, 0);
    if (!p) return NULL;
    p->hold = keep(hold);
    p->px = (const uint8_t *)(uintptr_t)px;
    p->count = count;
    p->kind = kind;
    p->step = kind == ONE ? 1 : kind == WORD ? 2 : 4;
    if (kind > ONE && kind <= FOUR && count >= RECENT && (p->recent = PyMem_Malloc(RECENT * sizeof(Made))))
        __builtin_memset(p->recent, 0, RECENT * sizeof(Made));
    return (PyObject *)p;
}
static void forget(Pixels *p) {
    for (int i = 0; p->recent && i < RECENT; i++) drop(&p->recent[i].made);
    if (p->recent) PyMem_Free(p->recent);
    p->recent = NULL;
}
static PyObject *pixels_next(PyObject *self) {
    Pixels *p = (Pixels *)self;
    if (p->at >= p->count) return NULL;
    const uint8_t *px = p->px + p->at++ * p->step;
    if (p->recent && p->at == RECENT + TRIAL && p->hits < TRIAL / 8) forget(p);
    if (!p->recent) return read_pixel(px, p->kind);
    uint32_t word;
    __builtin_memcpy(&word, px, 4);
    Made *m = p->recent + (word * 2654435761u >> 18);
    if (!m->made || m->word != word) {
        PyObject *t = read_pixel(px, p->kind);
        if (!t) return NULL;
        PyObject_GC_UnTrack(t); /* it holds nothing but ints, so the collector needn't look */
        drop(&m->made);
        m->made = t;
        m->word = word;
    } else p->hits += p->at > RECENT;
    return keep(m->made);
}
static PyObject *pixels_hint(PyObject *self, PyObject *none) {
    return (void)none, PyLong_FromLongLong(((Pixels *)self)->count - ((Pixels *)self)->at);
}
static void pixels_free(PyObject *self) {
    Pixels *p = (Pixels *)self;
    forget(p);
    drop(&p->hold);
    free_object(self);
}
static PyMethodDef pixels_methods[] = {{"__length_hint__", pixels_hint, METH_NOARGS, NULL}, {0}};
static PyType_Slot pixels_slots[] = {
    {TP_NEW, pixels_new}, {TP_DEALLOC, pixels_free}, {TP_ITER, keep_self}, {TP_ITERNEXT, pixels_next}, {TP_METHODS, pixels_methods}, {0, 0}};
static PyType_Spec pixels_spec = {"turboimg.Pixels", sizeof(Pixels), 0, 0, pixels_slots};

/* putdata clips each half of a 16-bit value by itself, and its `+ 0.0` turns -0.0 into 0.0. */
static int put_item(uint8_t *p, int kind, PyObject *item) {
    int64_t v;
    if (kind == REAL) {
        if (!IS(item, PyFloat_Type)) return 0;
        *(float *)p = (float)(PyFloat_AsDouble(item) + 0.0);
        return 1;
    }
    if (kind != WORD) return put(p, kind, item);
    if (!small_int(item, &v)) return 0;
    p[0] = clip(v % 256);
    p[1] = clip(v >> 8);
    return 1;
}

static PyObject *store(PyObject *self, PyObject *args) {
    PyObject *items;
    unsigned long long address;
    Py_ssize_t count, i = 0;
    int kind;
    (void)self;
    if (!PyArg_ParseTuple(args, "OKni", &items, &address, &count, &kind)) return NULL;
    uint8_t *p = (uint8_t *)(uintptr_t)address;
    int size = kind == ONE ? 1 : kind == WORD ? 2 : 4, list = IS(items, PyList_Type);
    if (list || IS(items, PyTuple_Type)) {
        Py_ssize_t n = list ? PyList_Size(items) : tuple_size(items);
        if (n > count) n = count;
        for (; i < n; i++, p += size)
            if (!put_item(p, kind, list ? PyList_GetItem(items, i) : PyTuple_GetItem(items, i))) break;
    }
    return PyLong_FromLongLong(i);
}

/* positions(address of columns, address of counts, width, rows, total) -> [(x, y), ...]: `counts` says how many of the
 * columns, both u32, belong to each row. The ints are shared: a row's y, and one x for each column. */
static PyObject *positions(PyObject *self, PyObject *args) {
    unsigned long long columns, counts;
    Py_ssize_t w, h, n, i = 0;
    (void)self;
    if (!PyArg_ParseTuple(args, "KKnnn", &columns, &counts, &w, &h, &n)) return NULL;
    const uint32_t *at = (const uint32_t *)(uintptr_t)columns, *count = (const uint32_t *)(uintptr_t)counts;
    PyObject **xs = PyMem_Malloc((size_t)(w ? w : 1) * sizeof *xs), *all = xs ? PyList_New(n) : NULL;
    Py_ssize_t made = 0;
    for (; all && made < w; made++)
        if (!(xs[made] = PyLong_FromLongLong(made))) drop(&all);
    for (Py_ssize_t y = 0; all && y < h; y++) {
        PyObject *row = count[y] ? PyLong_FromLongLong(y) : NULL;
        if (count[y] && !row) drop(&all);
        for (uint32_t k = 0; all && k < count[y] && i < n; k++, i++) {
            PyObject *t = PyTuple_New(2);
            if (!t) drop(&all);
            else {
                PyObject *x = keep(xs[at[i]]);
                keep(row);
                if (at_items) ((PyObject **)((char *)t + at_items))[0] = x, ((PyObject **)((char *)t + at_items))[1] = row;
                else PyTuple_SetItem(t, 0, x), PyTuple_SetItem(t, 1, row);
                PyList_SetItem(all, i, t);
            }
        }
        if (row) Py_DecRef(row);
    }
    while (made > 0) if (xs[--made]) Py_DecRef(xs[made]);
    PyMem_Free(xs);
    return all ? all : PyErr_Occurred() ? NULL : PyErr_NoMemory();
}

/* -- shapes ------------------------------------------------------------------------------------ */

/* Plain coordinates, as x, y doubles: a list or tuple of numbers, or of (x, y) tuples. */
static Py_ssize_t coord_count(PyObject *xy) {
    int list = IS(xy, PyList_Type);
    if (!list && !IS(xy, PyTuple_Type)) return 0;
    Py_ssize_t n = list ? PyList_Size(xy) : tuple_size(xy);
    if (n < 1) return 0;
    PyObject *first = list ? PyList_GetItem(xy, 0) : ITEM(xy, 0);
    return IS(first, PyTuple_Type) ? 2 * n : n & 1 ? 0 : n;
}

static int read_coords(PyObject *xy, double *out, Py_ssize_t count) {
    int list = IS(xy, PyList_Type);
    PyObject *first = list ? PyList_GetItem(xy, 0) : ITEM(xy, 0);
    if (IS(first, PyTuple_Type)) {
        for (Py_ssize_t i = 0; i < count / 2; i++) {
            PyObject *p = list ? PyList_GetItem(xy, i) : ITEM(xy, i);
            if (!IS(p, PyTuple_Type) || tuple_size(p) != 2) return 0;
            if (!as_double(ITEM(p, 0), out + 2 * i) || !as_double(ITEM(p, 1), out + 2 * i + 1)) return 0;
        }
        return 1;
    }
    for (Py_ssize_t i = 0; i < count; i++)
        if (!as_double(list ? PyList_GetItem(xy, i) : ITEM(xy, i), out + i)) return 0;
    return 1;
}

/* coords(xy) -> the doubles as bytes, or None if some of it isn't plain. */
static PyObject *coords(PyObject *self, PyObject *xy) {
    (void)self;
    Py_ssize_t n = coord_count(xy);
    PyObject *out = n ? PyBytes_FromStringAndSize(NULL, n * 8) : NULL;
    if (n && !out) return NULL;
    if (out && read_coords(xy, (double *)PyBytes_AsString(out), n)) return out;
    drop(&out);
    return keep(NONE);
}

/* The base of `ImagingDraw`: the same methods, for plain arguments. All else goes to the method of the
 * same name with `py_` in front, which also reports what is wrong. The structs are core/exports/draw.blood's. */
typedef struct { uint32_t w, h, pixel, spare; } Target;
typedef struct { double at[4]; uint32_t ink; int32_t width, fill; uint32_t what; } Shape;
typedef int32_t (*ShapeFn)(uint8_t *, uint64_t, const Target *, const Shape *);
typedef int32_t (*PathFn)(uint8_t *, uint64_t, const Target *, const Shape *, const double *, uint64_t, const uint8_t *, uint64_t);
enum { LINE = 0, RECT = 1, ELLIPSE = 2, LINES = 6, POINTS = 7, POLYGON = 8, NEED_EXACT = 2, FEW = 64 };
typedef struct {
    PyObject head;
    PyObject *im;
    Block *buf;
    uint8_t *px;
    uint64_t len;
    Target on;
} Pen;
static ShapeFn draw_shape;
static PathFn draw_path;
static PyObject *s_attach, *s_failed;

/* aim(im, address, bytes, width, height, pixel kind): `im` is about to be written, and owns its memory. */
static PyObject *pen_aim(PyObject *self, PyObject *args) {
    Pen *p = (Pen *)self;
    PyObject *im;
    unsigned long long px, len;
    int w, h, kind;
    if (!PyArg_ParseTuple(args, "OKKiii", &im, &px, &len, &w, &h, &kind)) return NULL;
    if (!is_core(im)) return PyErr_SetString(PyExc_TypeError, "expected an image"), NULL;
    drop(&p->im);
    drop((PyObject **)&p->buf);
    p->im = keep(im);
    p->buf = (Block *)core_buf(im, NULL);
    if (!p->buf) return NULL;
    p->px = (uint8_t *)(uintptr_t)px;
    p->len = len;
    p->on = (Target){(uint32_t)w, (uint32_t)h, (uint32_t)kind, 0};
    return keep(NONE);
}

static int pen_ready(PyObject *self) {
    Pen *p = (Pen *)self;
    if (p->buf && ((Core *)p->im)->buf == p->buf && p->buf->shares == 1) return 1;
    PyObject *r = PyObject_CallMethodObjArgs(self, s_attach, NULL);
    if (!r) return 0;
    Py_DecRef(r);
    return p->buf != NULL;
}

/* 1 done, 0 leave it to Python, -1 an error is set. */
static int pen_draw(PyObject *self, int what, PyObject *const *args, Py_ssize_t n) {
    Pen *p = (Pen *)self;
    double few[FEW], *xy = few;
    PyObject *many = NULL;
    int64_t ink, a = 0, b = 0;
    if (n < 2 || n > 4 || !small_int(args[1], &ink)) return 0;
    if (what == LINES ? n != 3 : what == POINTS && n != 2) return 0;
    if (n > 2 && !small_int(args[2], &a)) return 0;
    if (n > 3 && !small_int(args[3], &b)) return 0;
    Py_ssize_t count = coord_count(args[0]);
    if (!count || ((what == RECT || what == ELLIPSE) && count != 4) || (what == POLYGON && count < 4)) return 0;
    if (count > FEW) {
        many = PyBytes_FromStringAndSize(NULL, count * 8);
        if (!many) return -1;
        xy = (double *)PyBytes_AsString(many);
    }
    if (!read_coords(args[0], xy, count)) {
        drop(&many);
        return 0;
    }
    if (!pen_ready(self)) {
        drop(&many);
        return -1;
    }
    Shape s = {{0, 0, 0, 0}, (uint32_t)ink, (int32_t)b, (int32_t)a, (uint32_t)what};
    if (what == LINES) s.width = (int32_t)a, s.fill = 0; /* draw_lines(xy, ink, width) */
    int32_t status;
    if (what == RECT || what == ELLIPSE || (what == LINES && count == 4) || (what == POINTS && count == 2)) {
        if (what == LINES) s.what = LINE;
        for (int i = 0; i < count; i++) s.at[i] = xy[i];
        status = draw_shape(p->px, p->len, &p->on, &s);
    } else status = draw_path(p->px, p->len, &p->on, &s, xy, (uint64_t)count, NULL, 0);
    drop(&many);
    if (status == 1) return 1;
    if (status == NEED_EXACT) return 0;
    PyObject *code = PyLong_FromLong(status), *r = PyObject_CallMethodObjArgs(self, s_failed, code, NULL);
    drop(&code);
    if (!r) return -1;
    Py_DecRef(r);
    return 1;
}

static PyObject *pen_call(PyObject *self, int what, int name, PyObject *const *args, Py_ssize_t n) {
    int done = pen_draw(self, what, args, n);
    if (done < 0) return NULL;
    if (done) return keep(NONE);
    return by_python(self, name, args, n);
}
static PyObject *pen_rectangle(PyObject *s, PyObject *const *a, Py_ssize_t n) { return pen_call(s, RECT, PY_RECT, a, n); }
static PyObject *pen_ellipse(PyObject *s, PyObject *const *a, Py_ssize_t n) { return pen_call(s, ELLIPSE, PY_ELLIPSE, a, n); }
static PyObject *pen_lines(PyObject *s, PyObject *const *a, Py_ssize_t n) { return pen_call(s, LINES, PY_LINES, a, n); }
static PyObject *pen_points(PyObject *s, PyObject *const *a, Py_ssize_t n) { return pen_call(s, POINTS, PY_POINTS, a, n); }
static PyObject *pen_polygon(PyObject *s, PyObject *const *a, Py_ssize_t n) { return pen_call(s, POLYGON, PY_POLYGON, a, n); }

static void pen_free(PyObject *self) {
    Pen *p = (Pen *)self;
    drop(&p->im);
    drop((PyObject **)&p->buf);
    free_object(self);
}
static PyObject *pen_ink(PyObject *self, PyObject *const *args, Py_ssize_t n) {
    Core *c = (Core *)((Pen *)self)->im;
    const Mode *m = n == 1 && c && is_core((PyObject *)c) ? mode_of(c) : NULL;
    uint32_t ink;
    if (!m || m->pixelsize == 2 || !plain_ink(m, args[0], &ink)) return by_python(self, PY_INK, args, n);
    return PyLong_FromLong((int32_t)ink);
}

static PyMethodDef pen_methods[] = {
    {"draw_ink", FAST(pen_ink)},
    {"aim", pen_aim, METH_VARARGS, NULL}, {"draw_rectangle", FAST(pen_rectangle)}, {"draw_ellipse", FAST(pen_ellipse)},
    {"draw_lines", FAST(pen_lines)}, {"draw_points", FAST(pen_points)}, {"draw_polygon", FAST(pen_polygon)}, {0}};
static PyType_Slot pen_slots[] = {{TP_DEALLOC, pen_free}, {TP_METHODS, pen_methods}, {0, 0}};
static PyType_Spec pen_spec = {"turboimg.Pen", sizeof(Pen), 0, SUBCLASSES, pen_slots};

/* pens(address of ti_draw_shape, of ti_draw_path) */
static PyObject *pens(PyObject *self, PyObject *args) {
    unsigned long long shape, path;
    (void)self;
    if (!PyArg_ParseTuple(args, "KK", &shape, &path)) return NULL;
    draw_shape = (ShapeFn)(uintptr_t)shape;
    draw_path = (PathFn)(uintptr_t)path;
    return keep(NONE);
}

static PyMethodDef methods[] = {
    {"pens", pens, METH_VARARGS, "Hands over the two engine functions Pen calls."},
    {"coords", coords, METH_O, "Plain coordinates as packed doubles, or None."},
    {"look", look, METH_O, "Address and size of a memoryview."},
    {"setup", setup, METH_VARARGS, "Hands over what only ctypes knows."},
    {"capsule", capsule, METH_VARARGS, "Wraps an image's C struct for Pillow's own C extensions."},
    {"images", images, METH_VARARGS, "Hands over what images need from Python: see images.h."},
    {"access", access, METH_VARARGS, "Hands over the slow ways to read and write a pixel."},
    {"arrow_schema", arrow_schema, METH_VARARGS, NULL}, {"arrow_array", arrow_array, METH_VARARGS, NULL},
    {"arrow_look", arrow_look, METH_VARARGS, NULL}, {"small", small, METH_VARARGS, "Hands over the class of images and Python's `fill`."},
    {"fill", FAST(fill_image)}, {"merge", FAST(merge_images)},
    {"watch", watch, METH_O, "Whether new images report themselves to the allocator's statistics."},
    {"pool_clear", pool_clear, METH_NOARGS, "Frees all unused pixel memory."},
    {"pool_held", pool_held, METH_NOARGS, "Bytes of unused pixel memory kept for reuse."},
    {"bind", bind, METH_VARARGS, "Makes an engine export callable."},
    {"positions", positions, METH_VARARGS, "The places of pixels, as a list of (x, y)."},
    {"store", store, METH_VARARGS, "Writes leading plain pixels from a list or tuple; returns how many."},
    {0}};
static PyModuleDef module = {{{1, 0}, 0, 0, 0}, "_connector", 0, -1, methods, 0, 0, 0, 0};
static PyType_Slot access_slots[] = {
    {TP_DEALLOC, access_free},
    {MP_SUBSCRIPT, access_get}, {MP_ASS_SUBSCRIPT, access_set}, {0, 0}};
static PyType_Spec access_spec = {"turboimg.PixelAccess", sizeof(Access), 0, CLOSED, access_slots};

static Py_ssize_t core_length(PyObject *self) { return (Py_ssize_t)(((Core *)self)->xsize * ((Core *)self)->ysize); }
static PyMethodDef core_methods[] = {
    {"like", (PyCFunction)(void *)core_like, METH_VARARGS | METH_KEYWORDS, "A new image to write a result into. Its pixels start undefined."},
    {"copy", core_copy, METH_NOARGS, "An image that shares these pixels until either is written."},
    {"wptr", core_wptr, METH_NOARGS, "Address for writing in place. Splits from any copy that shares the buffer."},
    {"getpixel", FAST(core_getpixel)}, {"putpixel", FAST(core_putpixel)},
    {"pixel_access", FAST(core_pixel_access)}, {"crop", FAST(core_crop)}, {"paste", FAST(core_paste)},
    {"getbbox", FAST(core_getbbox)}, {"getcolors", FAST(core_getcolors)}, {"split", FAST(core_split)},
    {"resize", FAST(core_resize)}, {0}};
static PyType_Slot core_slots[] = {
    {TP_INIT, core_init}, {TP_DEALLOC, core_free}, {TP_TRAVERSE, core_traverse}, {TP_CLEAR, core_clear},
    {TP_METHODS, core_methods}, {TP_MEMBERS, core_members}, {TP_GETSET, core_getset}, {SQ_LENGTH, core_length}, {0, 0}};
static PyType_Spec core_spec = {"turboimg.Core", sizeof(Core), 0, SUBCLASSES | COLLECTED, core_slots};

static int add_type(PyObject *m, const char *name, PyType_Spec *spec, PyObject **where) {
    PyObject *t = PyType_FromSpec(spec);
    if (!t || PyModule_AddObjectRef(m, name, t) < 0) return 0;
    *where = t; /* kept for good */
    return 1;
}

EXPORT PyObject *PyInit__connector(void) {
    static PyObject *pen_type, *pixels_type;
    PyObject *m = PyModule_Create2(&module, 3 /* stable ABI */);
    for (int i = 0; i < PY_COUNT; i++)
        if (!(s_py[i] = PyUnicode_InternFromString(py_names[i]))) return NULL;
    s_attach = PyUnicode_InternFromString("_attach");
    s_failed = PyUnicode_InternFromString("_failed");
    s_drop = PyUnicode_InternFromString("drop");
    s_copy = PyUnicode_InternFromString("copy");
    if (!m || !s_attach || !s_failed || !s_drop || !s_copy || !make_constants()) return NULL;
    if (!add_type(m, "PixelAccess", &access_spec, &access_type) || !add_type(m, "Pen", &pen_spec, &pen_type) ||
        !add_type(m, "Pixels", &pixels_spec, &pixels_type) ||
        !add_type(m, "Buffer", &block_spec, &block_type) || !add_type(m, "Core", &core_spec, &core_type))
        return NULL;
    return m;
}
