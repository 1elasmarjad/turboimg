/* An optional fast lane between Python and the engine. It holds no image logic.
 *
 * ctypes needs about 300 ns to make a call; this needs about 40, which decides who wins on small
 * shapes and single pixels. Everything works without it, through ctypes.
 *
 *   setup(type of ctypes array types, convert)     -> call once; convert(object) gives an address as an int
 *   bind(address, argument_count, returns_u64, release_gil) -> callable taking what ctypes would take
 *   capsule(address, im)                           -> a "Pillow Imaging" capsule that keeps `im` alive
 *   PixelAccess(im, readonly, slow_get, slow_set)  -> what `Image.load()` returns
 *   store(items, address, count, bands)            -> how many leading items it could write
 *   Pen                                            -> the base of `ImagingDraw`, for plain arguments
 *   coords(list)                                   -> coordinates as packed doubles
 *
 * The prototypes below are Python's stable ABI, written out so that building needs no Python
 * headers and one binary serves every Python from 3.10 on (not the free-threaded builds). */
#include <stddef.h>
#include <stdint.h>

#ifdef _WIN32
#define API __declspec(dllimport)
#define EXPORT __declspec(dllexport)
int _fltused = 1; /* linked without a C runtime, which would define it */
#else
#define API
#define EXPORT __attribute__((visibility("default")))
#endif

typedef intptr_t Py_ssize_t;
typedef struct PyObject {
    Py_ssize_t refs;
    struct PyObject *type;
} PyObject;
typedef PyObject *(*PyCFunction)(PyObject *, PyObject *);
typedef struct { const char *name; PyCFunction fn; int flags; const char *doc; } PyMethodDef;
typedef struct { PyObject base; void *init, *copy; Py_ssize_t index; } PyModuleDef_Base;
typedef struct {
    PyModuleDef_Base base; const char *name, *doc; Py_ssize_t size; PyMethodDef *methods;
    void *slots, *traverse, *clear, *free;
} PyModuleDef;
typedef struct { int slot; void *fn; } PyType_Slot;
typedef struct { const char *name; int size, itemsize; unsigned flags; PyType_Slot *slots; } PyType_Spec;

API extern PyObject PyTuple_Type, PyLong_Type, PyBytes_Type, PyByteArray_Type, PyFloat_Type, PyList_Type, _Py_NoneStruct;
API extern PyObject *PyExc_TypeError, *PyExc_ValueError;
API PyObject *PyModule_Create2(PyModuleDef *, int);
API int PyModule_AddObjectRef(PyObject *, const char *, PyObject *);
API PyObject *PyType_FromSpec(PyType_Spec *);
API PyObject *PyType_GenericAlloc(PyObject *, Py_ssize_t);
API void *PyType_GetSlot(PyObject *, int);
API PyObject *PyCFunction_NewEx(PyMethodDef *, PyObject *, PyObject *);
API PyObject *PyBytes_FromStringAndSize(const char *, Py_ssize_t);
API char *PyBytes_AsString(PyObject *);
API char *PyByteArray_AsString(PyObject *);
API int PyArg_ParseTuple(PyObject *, const char *, ...);
API unsigned long long PyLong_AsUnsignedLongLongMask(PyObject *);
API long long PyLong_AsLongLongAndOverflow(PyObject *, int *);
API PyObject *PyLong_FromLong(long);
API PyObject *PyLong_FromLongLong(long long);
API PyObject *PyLong_FromUnsignedLongLong(unsigned long long);
API PyObject *PyFloat_FromDouble(double);
API double PyFloat_AsDouble(PyObject *);
API PyObject *PyTuple_New(Py_ssize_t);
API int PyTuple_SetItem(PyObject *, Py_ssize_t, PyObject *);
API PyObject *PyTuple_GetItem(PyObject *, Py_ssize_t);
API Py_ssize_t PyTuple_Size(PyObject *);
API PyObject *PyList_GetItem(PyObject *, Py_ssize_t);
API Py_ssize_t PyList_Size(PyObject *);
API PyObject *PyObject_GetAttr(PyObject *, PyObject *);
API int PyObject_SetAttr(PyObject *, PyObject *, PyObject *);
API PyObject *PyObject_CallFunctionObjArgs(PyObject *, ...);
API PyObject *PyObject_CallMethodObjArgs(PyObject *, PyObject *, ...);
API PyObject *PyObject_CallObject(PyObject *, PyObject *);
API PyObject *PyUnicode_InternFromString(const char *);
API PyObject *PyErr_Occurred(void);
API void PyErr_Clear(void);
API void PyErr_SetString(PyObject *, const char *);
API int PyObject_AsWriteBuffer(PyObject *, void **, Py_ssize_t *); /* kept for the stable ABI */
API PyObject *PyCapsule_New(void *, const char *, void (*)(PyObject *));
API int PyCapsule_SetContext(PyObject *, void *);
API void *PyCapsule_GetContext(PyObject *);
API void *PyEval_SaveThread(void);
API void PyEval_RestoreThread(void *);
API void Py_IncRef(PyObject *);
API void Py_DecRef(PyObject *);

#define IS(o, T) ((o)->type == &T)
#define METH_VARARGS 1
#define METH_O 8
#define METH_FASTCALL 0x80

/* A plain int that fits 32 bits. Anything else (bool, subclass, too big) goes the slow way. */
static inline int small_int(PyObject *o, int64_t *out) {
    int over;
    if (!IS(o, PyLong_Type)) return 0;
    *out = PyLong_AsLongLongAndOverflow(o, &over);
    return !over && *out >= INT32_MIN && *out <= INT32_MAX;
}

/* -- engine calls ---------------------------------------------------------------------------- */

typedef uint64_t (*Engine)(uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t,
                           uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t,
                           uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t);
enum { MAX_ARGS = 24 };
struct bound { Engine fn; int count, wide, release; };
static PyObject *array_meta, *convert;

/* A ctypes array is its memory; byref(), pointers and the rest are left to ctypes itself. */
static int address_of(PyObject *o, uint64_t *out) {
    void *p;
    Py_ssize_t n;
    if (o->type->type == array_meta) {
        if (PyObject_AsWriteBuffer(o, &p, &n) < 0) return 0;
        *out = (uint64_t)(uintptr_t)p;
        return 1;
    }
    PyObject *v = PyObject_CallFunctionObjArgs(convert, o, NULL);
    if (!v) return 0;
    *out = PyLong_AsUnsignedLongLongMask(v);
    Py_DecRef(v);
    return !(*out == (uint64_t)-1 && PyErr_Occurred());
}

static PyObject *setup(PyObject *self, PyObject *args) {
    (void)self;
    if (!PyArg_ParseTuple(args, "OO", &array_meta, &convert)) return NULL;
    Py_IncRef(array_meta);
    Py_IncRef(convert);
    Py_IncRef(&_Py_NoneStruct);
    return &_Py_NoneStruct;
}

static PyObject *call(PyObject *self, PyObject *const *args, Py_ssize_t n) {
    struct bound b = *(struct bound *)PyBytes_AsString(self);
    uint64_t a[MAX_ARGS] = {0};
    if (n != b.count) {
        PyErr_SetString(PyExc_TypeError, "wrong number of arguments to an engine function");
        return NULL;
    }
    for (Py_ssize_t i = 0; i < n; i++) {
        PyObject *o = args[i];
        if (IS(o, PyLong_Type)) a[i] = PyLong_AsUnsignedLongLongMask(o);
        else if (o == &_Py_NoneStruct) a[i] = 0;
        else if (IS(o, PyBytes_Type)) a[i] = (uint64_t)PyBytes_AsString(o);
        else if (IS(o, PyByteArray_Type)) a[i] = (uint64_t)PyByteArray_AsString(o);
        else if (!address_of(o, a + i)) return NULL;
    }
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
    (void)self;
    if (!PyArg_ParseTuple(args, "Kiii", &address, &b.count, &b.wide, &b.release)) return NULL;
    if (!address || b.count < 0 || b.count > MAX_ARGS) {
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

enum { ONE = 1, TWO, THREE, FOUR, WORD, INT, REAL }; /* how a pixel reads: bytes by band count, u16, i32, f32 */
typedef struct {
    PyObject head;
    PyObject *im, *slow_get, *slow_set;
    PyObject *buf; /* the buffer `px` points into; owned, so its address can't be reused under us */
    PyObject *mode; /* likewise; setalpha and putpalette change it in place */
    uint8_t *px;
    int64_t w, h, stride;
    int kind, size, readonly;
} Access;
static ptrdiff_t at_buf, at_mode, at_shares; /* where those __slots__ live; 0 while unknown */
static PyObject *one; /* CPython keeps a single object for the int 1 */
static PyObject *byte_ints[256];
static ptrdiff_t at_items; /* where a tuple's items start (3.14 moved them), 0 while unknown */
#define ITEM(t, i) (at_items ? ((PyObject **)((char *)(t) + at_items))[i] : PyTuple_GetItem(t, i))

/* False only when memory runs out. */
static int make_constants(void) {
    PyObject *t = PyTuple_New(2);
    if (!t) return 0;
    for (int i = 0; i < 256; i++)
        if (!(byte_ints[i] = PyLong_FromLong(i))) return 0;
    one = byte_ints[1];
    for (int i = 0; i < 2; i++) {
        Py_IncRef(byte_ints[7 + i]);
        PyTuple_SetItem(t, i, byte_ints[7 + i]);
    }
    /* A tuple is the object head, its length, and on some versions its hash, before the items. */
    for (int at = 3; at <= 4; at++)
        if (((PyObject **)t)[at] == byte_ints[7]) {
            if (at == 4 || ((PyObject **)t)[at + 1] == byte_ints[8]) at_items = at * (ptrdiff_t)sizeof(void *);
            break;
        }
    Py_DecRef(t);
    return 1;
}
#define SLOT(o, at) (*(PyObject **)((char *)(o) + (at)))
static PyObject *s_buf, *s_ptr, *s_shares, *s_xsize, *s_ysize, *s_bands, *s_type, *s_pixelsize, *s_mode_swapped, *s_mode;

static void drop(PyObject **o) {
    if (*o) Py_DecRef(*o);
    *o = NULL;
}

static int number(PyObject *o, PyObject *name, int64_t *out) {
    PyObject *v = PyObject_GetAttr(o, name);
    int over;
    if (!v) return 0;
    *out = PyLong_AsLongLongAndOverflow(v, &over);
    Py_DecRef(v);
    return !over && !(*out == -1 && PyErr_Occurred());
}

/* The stable ABI has no call for a slot's place, so look: put `probe` in it and search the object. */
static ptrdiff_t place_of(PyObject *o, PyObject *name, Py_ssize_t size) {
    PyObject *probe = PyBytes_FromStringAndSize("probe", 5), *old = PyObject_GetAttr(o, name);
    ptrdiff_t found = 0;
    if (probe && old && PyObject_SetAttr(o, name, probe) == 0) {
        for (Py_ssize_t at = sizeof(PyObject); at + (Py_ssize_t)sizeof(void *) <= size; at += sizeof(void *))
            if (SLOT(o, at) == probe) found = at;
        PyObject_SetAttr(o, name, old);
    }
    PyErr_Clear();
    drop(&probe);
    drop(&old);
    return found;
}

/* learn(image, its size, its buffer, its size): both must be of the exact class every image uses. */
static PyObject *image_type, *buffer_type;
static PyObject *learn(PyObject *self, PyObject *args) {
    PyObject *im, *buf;
    Py_ssize_t im_size, buf_size;
    (void)self;
    if (!PyArg_ParseTuple(args, "OnOn", &im, &im_size, &buf, &buf_size)) return NULL;
    at_mode = place_of(im, s_mode, im_size);
    at_shares = place_of(buf, s_shares, buf_size);
    at_buf = at_mode && at_shares ? place_of(im, s_buf, im_size) : 0;
    Py_IncRef(image_type = im->type);
    Py_IncRef(buffer_type = buf->type);
    return PyLong_FromLong(at_buf != 0);
}

/* Points `a` at the image's current memory. `im.buf` changes when a shared image splits. */
static int attach(Access *a, int writing) {
    if (at_buf && a->buf && a->im->type == image_type && SLOT(a->im, at_buf) == a->buf && SLOT(a->im, at_mode) == a->mode &&
        a->buf->type == buffer_type && (!writing || SLOT(a->buf, at_shares) == one))
        return a->kind;
    PyObject *buf = PyObject_GetAttr(a->im, s_buf), *mode = PyObject_GetAttr(a->im, s_mode);
    int64_t v, bands, type;
    int ok = 1;
    if (!buf || !mode) goto fail;
    if (buf != a->buf || mode != a->mode) {
        if (!number(buf, s_ptr, &v)) goto fail;
        a->px = (uint8_t *)(uintptr_t)v;
        if (!number(a->im, s_xsize, &a->w) || !number(a->im, s_ysize, &a->h) || !number(a->im, s_bands, &bands) ||
            !number(a->im, s_type, &type) || !number(a->im, s_pixelsize, &v))
            goto fail;
        a->size = (int)v;
        a->stride = a->w * v;
        a->kind = type == 0 ? (int)bands : type == 1 ? INT : type == 2 ? REAL : WORD;
        if (a->kind == WORD) { /* big-endian images take the slow way */
            if (!number(a->im, s_mode_swapped, &v)) goto fail;
            if (v) a->kind = 0;
        }
        drop(&a->buf);
        drop(&a->mode);
        Py_IncRef(a->buf = buf);
        Py_IncRef(a->mode = mode);
    }
    if (writing) ok = number(buf, s_shares, &v) && v == 1;
    Py_DecRef(buf);
    Py_DecRef(mode);
    if (!ok) PyErr_Clear();
    return ok && a->kind;
fail:
    drop(&buf);
    drop(&mode);
    drop(&a->buf);
    drop(&a->mode);
    PyErr_Clear();
    return 0;
}

static uint8_t *locate(Access *a, PyObject *xy) {
    int64_t x, y;
    if (!IS(xy, PyTuple_Type) || PyTuple_Size(xy) != 2) return NULL;
    if (!small_int(ITEM(xy, 0), &x) || !small_int(ITEM(xy, 1), &y)) return NULL;
    if (x < 0) x += a->w;
    if (y < 0) y += a->h;
    if (x < 0 || y < 0 || x >= a->w || y >= a->h) return NULL;
    return a->px + y * a->stride + x * a->size;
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

static PyObject *access_get(PyObject *self, PyObject *xy) {
    static const uint8_t in_order[4] = {0, 1, 2, 3}, two[2] = {0, 3};
    Access *a = (Access *)self;
    uint8_t *p = attach(a, 0) ? locate(a, xy) : NULL;
    if (p) switch (a->kind) {
        case ONE: Py_IncRef(byte_ints[*p]); return byte_ints[*p];
        case TWO: return bytes_tuple(p, two, 2);
        case THREE: return bytes_tuple(p, in_order, 3);
        case FOUR: return bytes_tuple(p, in_order, 4);
        case WORD: return PyLong_FromLong(p[0] | p[1] << 8);
        case INT: return PyLong_FromLong(*(int32_t *)p);
        case REAL: return PyFloat_FromDouble(*(float *)p);
    }
    return PyObject_CallFunctionObjArgs(a->slow_get, a->im, xy, NULL);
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
    Py_ssize_t n = PyTuple_Size(color);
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
    uint8_t *p = attach(a, 1) ? locate(a, xy) : NULL;
    if (p && put(p, a->kind, color)) return 0;
    PyObject *r = PyObject_CallFunctionObjArgs(a->slow_set, a->im, xy, color, NULL);
    if (!r) return -1;
    Py_DecRef(r);
    return 0;
}

static PyObject *access_new(PyObject *type, PyObject *args, PyObject *kw) {
    PyObject *im, *get, *set;
    int readonly;
    (void)kw;
    if (!PyArg_ParseTuple(args, "OiOO", &im, &readonly, &get, &set)) return NULL;
    Access *a = (Access *)PyType_GenericAlloc(type, 0);
    if (!a) return NULL;
    Py_IncRef(a->im = im);
    Py_IncRef(a->slow_get = get);
    Py_IncRef(a->slow_set = set);
    a->readonly = readonly;
    return (PyObject *)a;
}

static void access_free(PyObject *self) {
    Access *a = (Access *)self;
    PyObject *type = self->type;
    Py_DecRef(a->im);
    Py_DecRef(a->slow_get);
    Py_DecRef(a->slow_set);
    drop(&a->buf);
    drop(&a->mode);
    ((void (*)(void *))PyType_GetSlot(type, 74 /* Py_tp_free */))(self);
    Py_DecRef(type);
}

/* -- many pixels ----------------------------------------------------------------------------- */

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
        Py_ssize_t n = list ? PyList_Size(items) : PyTuple_Size(items);
        if (n > count) n = count;
        for (; i < n; i++, p += size)
            if (!put_item(p, kind, list ? PyList_GetItem(items, i) : PyTuple_GetItem(items, i))) break;
    }
    return PyLong_FromLongLong(i);
}

/* -- shapes ------------------------------------------------------------------------------------ */

/* Plain coordinates, as x, y doubles: a list or tuple of numbers, or of (x, y) tuples. */
static inline int as_double(PyObject *o, double *out) {
    int64_t v;
    if (IS(o, PyFloat_Type)) return *out = PyFloat_AsDouble(o), 1;
    if (!small_int(o, &v)) return 0;
    *out = (double)v;
    return 1;
}

static Py_ssize_t coord_count(PyObject *xy) {
    int list = IS(xy, PyList_Type);
    if (!list && !IS(xy, PyTuple_Type)) return 0;
    Py_ssize_t n = list ? PyList_Size(xy) : PyTuple_Size(xy);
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
            if (!IS(p, PyTuple_Type) || PyTuple_Size(p) != 2) return 0;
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
    Py_IncRef(&_Py_NoneStruct);
    return &_Py_NoneStruct;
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
    PyObject *im, *buf;
    uint8_t *px;
    uint64_t len;
    Target on;
} Pen;
static ShapeFn draw_shape;
static PathFn draw_path;
static PyObject *s_attach, *s_failed, *s_py[5];

/* aim(im, address, bytes, width, height, pixel kind): `im` is about to be written, and owns its memory. */
static PyObject *pen_aim(PyObject *self, PyObject *args) {
    Pen *p = (Pen *)self;
    PyObject *im;
    unsigned long long px, len;
    int w, h, kind;
    if (!PyArg_ParseTuple(args, "OKKiii", &im, &px, &len, &w, &h, &kind)) return NULL;
    drop(&p->im);
    drop(&p->buf);
    Py_IncRef(p->im = im);
    p->buf = PyObject_GetAttr(im, s_buf);
    if (!p->buf) return NULL;
    p->px = (uint8_t *)(uintptr_t)px;
    p->len = len;
    p->on = (Target){(uint32_t)w, (uint32_t)h, (uint32_t)kind, 0};
    Py_IncRef(&_Py_NoneStruct);
    return &_Py_NoneStruct;
}

static int pen_ready(PyObject *self) {
    Pen *p = (Pen *)self;
    if (p->buf && SLOT(p->im, at_buf) == p->buf && SLOT(p->buf, at_shares) == one) return 1;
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
    if (!at_buf || n < 2 || n > 4 || !small_int(args[1], &ink)) return 0;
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
    if (done) {
        Py_IncRef(&_Py_NoneStruct);
        return &_Py_NoneStruct;
    }
    PyObject *slow = PyObject_GetAttr(self, s_py[name]), *all = slow ? PyTuple_New(n) : NULL, *r = NULL;
    for (Py_ssize_t i = 0; all && i < n; i++) {
        Py_IncRef(args[i]);
        PyTuple_SetItem(all, i, args[i]);
    }
    if (all) r = PyObject_CallObject(slow, all);
    drop(&all);
    drop(&slow);
    return r;
}
static PyObject *pen_rectangle(PyObject *s, PyObject *const *a, Py_ssize_t n) { return pen_call(s, RECT, 0, a, n); }
static PyObject *pen_ellipse(PyObject *s, PyObject *const *a, Py_ssize_t n) { return pen_call(s, ELLIPSE, 1, a, n); }
static PyObject *pen_lines(PyObject *s, PyObject *const *a, Py_ssize_t n) { return pen_call(s, LINES, 2, a, n); }
static PyObject *pen_points(PyObject *s, PyObject *const *a, Py_ssize_t n) { return pen_call(s, POINTS, 3, a, n); }
static PyObject *pen_polygon(PyObject *s, PyObject *const *a, Py_ssize_t n) { return pen_call(s, POLYGON, 4, a, n); }

static void pen_free(PyObject *self) {
    Pen *p = (Pen *)self;
    PyObject *type = self->type;
    drop(&p->im);
    drop(&p->buf);
    ((void (*)(void *))PyType_GetSlot(type, 74 /* Py_tp_free */))(self);
    Py_DecRef(type);
}
#define FAST(f) (PyCFunction)(void *)f, METH_FASTCALL, NULL
static PyMethodDef pen_methods[] = {
    {"aim", pen_aim, METH_VARARGS, NULL}, {"draw_rectangle", FAST(pen_rectangle)}, {"draw_ellipse", FAST(pen_ellipse)},
    {"draw_lines", FAST(pen_lines)}, {"draw_points", FAST(pen_points)}, {"draw_polygon", FAST(pen_polygon)}, {0}};
static PyType_Slot pen_slots[] = {{52 /* tp_dealloc */, pen_free}, {64 /* tp_methods */, pen_methods}, {0, 0}};
static PyType_Spec pen_spec = {"turboimg.Pen", sizeof(Pen), 0, 1 << 10 /* BASETYPE */, pen_slots};

/* pens(address of ti_draw_shape, of ti_draw_path) */
static PyObject *pens(PyObject *self, PyObject *args) {
    unsigned long long shape, path;
    (void)self;
    if (!PyArg_ParseTuple(args, "KK", &shape, &path)) return NULL;
    draw_shape = (ShapeFn)(uintptr_t)shape;
    draw_path = (PathFn)(uintptr_t)path;
    Py_IncRef(&_Py_NoneStruct);
    return &_Py_NoneStruct;
}

static PyMethodDef methods[] = {
    {"pens", pens, METH_VARARGS, "Hands over the two engine functions Pen calls."},
    {"coords", coords, METH_O, "Plain coordinates as packed doubles, or None."},
    {"setup", setup, METH_VARARGS, "Hands over what only ctypes knows."},
    {"capsule", capsule, METH_VARARGS, "Wraps an image's C struct for Pillow's own C extensions."},
    {"learn", learn, METH_VARARGS, "Finds where images keep the attributes a pixel access needs."},
    {"bind", bind, METH_VARARGS, "Makes an engine export callable."},
    {"store", store, METH_VARARGS, "Writes leading plain pixels from a list or tuple; returns how many."},
    {0}};
static PyModuleDef module = {{{1, 0}, 0, 0, 0}, "_connector", 0, -1, methods, 0, 0, 0, 0};
static PyType_Slot access_slots[] = {
    {65 /* tp_new */, access_new}, {52 /* tp_dealloc */, access_free},
    {5 /* mp_subscript */, access_get}, {3 /* mp_ass_subscript */, access_set}, {0, 0}};
static PyType_Spec access_spec = {"turboimg.PixelAccess", sizeof(Access), 0, 0 /* DEFAULT */, access_slots};

EXPORT PyObject *PyInit__connector(void) {
    PyObject *m = PyModule_Create2(&module, 3 /* stable ABI */), *t = PyType_FromSpec(&access_spec), *pen = PyType_FromSpec(&pen_spec);
    static const char *const names[5] = {"py_draw_rectangle", "py_draw_ellipse", "py_draw_lines", "py_draw_points", "py_draw_polygon"};
    for (int i = 0; i < 5; i++) s_py[i] = PyUnicode_InternFromString(names[i]);
    s_attach = PyUnicode_InternFromString("_attach");
    s_failed = PyUnicode_InternFromString("_failed");
    s_buf = PyUnicode_InternFromString("buf");
    s_ptr = PyUnicode_InternFromString("ptr");
    s_shares = PyUnicode_InternFromString("shares");
    s_xsize = PyUnicode_InternFromString("xsize");
    s_ysize = PyUnicode_InternFromString("ysize");
    s_bands = PyUnicode_InternFromString("bands");
    s_type = PyUnicode_InternFromString("type");
    s_pixelsize = PyUnicode_InternFromString("pixelsize");
    s_mode_swapped = PyUnicode_InternFromString("swapped");
    s_mode = PyUnicode_InternFromString("mode");
    if (!make_constants()) return NULL;
    if (!m || !t || !pen || PyModule_AddObjectRef(m, "PixelAccess", t) < 0 || PyModule_AddObjectRef(m, "Pen", pen) < 0) return NULL;
    Py_DecRef(t);
    Py_DecRef(pen);
    return m;
}
