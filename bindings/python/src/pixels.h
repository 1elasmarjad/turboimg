/* Many pixels at once: lists and iterators of them, in both directions. */

/* Asking Python for each item of a list costs more than using it. Where a list keeps its items and a float its
 * value is learnt here from examples, as in images.h; what doesn't fit stays 0 and Python is asked. */
static int lists_known, floats_known;

/* False only when memory runs out. */
static int learn_lists(void) {
    static const double tries[] = {0.0, -0.0, 1.5, -1e300, 3.0e-310};
    PyObject *l = PyList_New(3);
    if (!l) return 0;
    for (int i = 0; i < 3; i++) PyList_SetItem(l, i, keep(byte_ints[40 + i]));
    /* The object head, the length, then where the items are. */
    if (((Py_ssize_t *)l)[2] == 3) {
        PyObject **items = ((PyObject ***)l)[3];
        lists_known = items && ((uintptr_t)items & 7) == 0;
        for (int i = 0; lists_known && i < 3; i++) lists_known = items[i] == byte_ints[40 + i];
    }
    Py_DecRef(l);
    floats_known = 1;
    for (int i = 0; i < 5; i++) {
        PyObject *f = PyFloat_FromDouble(tries[i]);
        if (!f) return 0;
        floats_known &= __builtin_memcmp((char *)f + sizeof(PyObject), &tries[i], 8) == 0;
        Py_DecRef(f);
    }
    return 1;
}

/* The items of a list or tuple, or NULL to ask for them one by one. Good until Python code runs again. */
static inline PyObject *const *items_of(PyObject *o) {
    if (IS(o, PyList_Type)) return lists_known ? ((PyObject ***)o)[3] : NULL;
    return at_items ? (PyObject **)((char *)o + at_items) : NULL;
}

/* Item `i` of a new tuple, whose reference is handed over. */
static inline void set_item(PyObject *t, int i, PyObject *v) {
    if (at_items) ((PyObject **)((char *)t + at_items))[i] = v;
    else PyTuple_SetItem(t, i, v);
}

/* colors(address, count, kind) -> [(count, colour), ...] from entries of ti_getcolors, `count << 32 | colour`. */
static PyObject *colors(PyObject *self, PyObject *args) {
    unsigned long long address;
    Py_ssize_t n;
    int kind;
    (void)self;
    if (!PyArg_ParseTuple(args, "Kni", &address, &n, &kind)) return NULL;
    const uint8_t *p = (const uint8_t *)(uintptr_t)address;
    PyObject *all = PyList_New(n);
    for (Py_ssize_t i = 0; all && i < n; i++, p += 8) {
        uint32_t count;
        __builtin_memcpy(&count, p + 4, 4);
        PyObject *pair = PyTuple_New(2), *color = read_pixel(p, kind);
        PyObject *times = count < 256 ? keep(byte_ints[count]) : PyLong_FromLongLong(count);
        if (!pair || !color || !times) {
            drop(&pair);
            drop(&color);
            drop(&times);
            drop(&all);
            break;
        }
        set_item(pair, 0, times);
        set_item(pair, 1, color);
        PyList_SetItem(all, i, pair);
    }
    return all;
}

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
        if (IS(item, PyFloat_Type)) *(float *)p = (float)(PyFloat_AsDouble(item) + 0.0);
        else if (small_int(item, &v)) *(float *)p = (float)v;
        else return 0;
        return 1;
    }
    if (kind != WORD) return put(p, kind, item);
    if (!small_int(item, &v)) return 0;
    p[0] = clip(v % 256);
    p[1] = clip(v >> 8);
    return 1;
}

/* Each writes leading items and says how many: up to the first that isn't plain. No Python code runs meanwhile. */
static Py_ssize_t store_floats(float *p, PyObject *const *at, Py_ssize_t n) {
    Py_ssize_t i = 0;
    for (; i < n && (__builtin_prefetch(at[i + 32 < n ? i + 32 : i]), IS(at[i], PyFloat_Type)); i++) p[i] = (float)(*(const double *)((const char *)at[i] + sizeof(PyObject)) + 0.0);
    return i;
}

static Py_ssize_t store_bytes(uint8_t *p, PyObject *const *at, Py_ssize_t n) {
    Py_ssize_t i = 0;
    for (; i < n; i++) {
        uintptr_t v = (uintptr_t)at[i] - (uintptr_t)byte_ints[0];
        if (v >= 256 * BYTE_STEP) break;
        p[i] = (uint8_t)(v / BYTE_STEP);
    }
    return i;
}

static Py_ssize_t store_colors(uint8_t *p, PyObject *const *at, Py_ssize_t n, int bands) {
    const uintptr_t zero = (uintptr_t)byte_ints[0];
    Py_ssize_t i = 0;
    for (; i < n; i++) {
        if (i + 24 < n) __builtin_prefetch((char *)at[i + 24] + 8), __builtin_prefetch((char *)at[i + 24] + 56);
        if (!IS(at[i], PyTuple_Type) || tuple_size(at[i]) != bands) break;
        PyObject *const *c = (PyObject **)((char *)at[i] + at_items);
        uintptr_t r = (uintptr_t)c[0] - zero, g = (uintptr_t)c[1] - zero, b = (uintptr_t)c[2] - zero;
        uintptr_t a = bands == 4 ? (uintptr_t)c[3] - zero : 255 * BYTE_STEP;
        if (r >= 256 * BYTE_STEP || g >= 256 * BYTE_STEP || b >= 256 * BYTE_STEP || a >= 256 * BYTE_STEP) break;
        uint32_t word = (uint32_t)(r / BYTE_STEP | g / BYTE_STEP << 8 | b / BYTE_STEP << 16 | a / BYTE_STEP << 24);
        __builtin_memcpy(p + i * 4, &word, 4);
    }
    return i;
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
        PyObject *const *at = items_of(items);
        while (i < n) {
            Py_ssize_t from = i;
            if (!at) {}
            else if (kind == REAL && floats_known) i += store_floats((float *)p + i, at + i, n - i);
            else if (kind == ONE && bytes_even) i += store_bytes(p + i, at + i, n - i);
            else if ((kind == THREE || kind == FOUR) && bytes_even && at_items) i += store_colors(p + i * 4, at + i, n - i, kind);
            /* One at a time for what needs a closer look, then back to the fast loop. */
            for (Py_ssize_t end = i - from < 16 ? i + 64 : i + 1; i < n && i < end; i++)
                if (!put_item(p + i * size, kind, at ? at[i] : list ? PyList_GetItem(items, i) : PyTuple_GetItem(items, i))) goto done;
        }
    }
done:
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
                set_item(t, 0, x);
                set_item(t, 1, row);
                PyList_SetItem(all, i, t);
            }
        }
        if (row) Py_DecRef(row);
    }
    while (made > 0) if (xs[--made]) Py_DecRef(xs[made]);
    PyMem_Free(xs);
    return all ? all : PyErr_Occurred() ? NULL : PyErr_NoMemory();
}
