/* Arrow's C data interface: the structs, and what frees them. Which layouts are allowed is decided in
 * `_core/foreign.py`, which also has all of this through ctypes, at twenty times the cost. */

void *calloc(size_t, size_t);
void free(void *);

typedef struct ArrowSchema {
    const char *format, *name, *metadata;
    int64_t flags, n_children;
    struct ArrowSchema **children, *dictionary;
    void (*release)(struct ArrowSchema *);
    void *private_data;
} ArrowSchema;
typedef struct ArrowArray {
    int64_t length, null_count, offset, n_buffers, n_children;
    const void **buffers;
    struct ArrowArray **children, *dictionary;
    void (*release)(struct ArrowArray *);
    void *private_data;
} ArrowArray;

/* A consumer may move a struct, or a child out of its parent, before releasing it. So each struct owns, through
 * `private_data`, one block with all it points to, its child's struct included. */
typedef struct { ArrowSchema child, *table[1]; char text[]; } SchemaOwned;
typedef struct { ArrowArray child, *table[1]; const void *buffers[2]; PyObject *keep; } ArrayOwned;

static void release_schema(ArrowSchema *s) {
    SchemaOwned *own = s->private_data;
    if (s->n_children && own->child.release) own->child.release(&own->child);
    s->release = NULL;
    free(own);
}
static void release_array(ArrowArray *a) { /* on any thread, with or without the interpreter's lock */
    ArrayOwned *own = a->private_data;
    if (a->n_children && own->child.release) own->child.release(&own->child);
    a->release = NULL;
    int lock = PyGILState_Ensure();
    Py_DecRef(own->keep);
    PyGILState_Release(lock);
    free(own);
}

/* The strings are copied, each with its closing zero; `metadata` says itself how long it is. */
static int fill_schema(ArrowSchema *s, const char *format, const char *name, const char *metadata, Py_ssize_t size) {
    size_t f = __builtin_strlen(format) + 1, n = __builtin_strlen(name) + 1;
    SchemaOwned *own = calloc(1, sizeof *own + f + n + (size_t)size);
    if (!own) return 0;
    *s = (ArrowSchema){.format = own->text, .name = own->text + f, .release = release_schema, .private_data = own};
    __builtin_memcpy(own->text, format, f);
    __builtin_memcpy(own->text + f, name, n);
    if (size) s->metadata = __builtin_memcpy(own->text + f + n, metadata, (size_t)size);
    return 1;
}
static int fill_array(ArrowArray *a, int64_t length, const void *data, int buffers, PyObject *hold) {
    ArrayOwned *own = calloc(1, sizeof *own);
    if (!own) return 0;
    own->keep = keep(hold);
    own->buffers[1] = data;
    *a = (ArrowArray){.length = length, .n_buffers = buffers, .buffers = own->buffers, .release = release_array, .private_data = own};
    return 1;
}

static const char SCHEMA[] = "arrow_schema", ARRAY[] = "arrow_array";
static void drop_schema(PyObject *capsule) {
    ArrowSchema *s = PyCapsule_GetPointer(capsule, SCHEMA);
    if (s && s->release) s->release(s);
    free(s);
}
static void drop_array(PyObject *capsule) {
    ArrowArray *a = PyCapsule_GetPointer(capsule, ARRAY);
    if (a && a->release) a->release(a);
    free(a);
}

/* arrow_schema(format, name, metadata, four): with `four`, a list of four such values for each pixel. */
static PyObject *arrow_schema(PyObject *self, PyObject *args) {
    const char *format, *name;
    PyObject *about;
    int four;
    (void)self;
    if (!PyArg_ParseTuple(args, "yyOp", &format, &name, &about, &four)) return NULL;
    const char *metadata = PyBytes_AsString(about); /* "y#" means something else before Python 3.13 */
    if (!metadata) return NULL;
    Py_ssize_t size = PyBytes_Size(about);
    ArrowSchema *s = calloc(1, sizeof *s);
    if (!s) return PyErr_NoMemory();
    int ok = four ? fill_schema(s, "+w:4", "", NULL, 0) : fill_schema(s, format, name, metadata, size);
    if (ok && four) {
        SchemaOwned *own = s->private_data;
        if (fill_schema(&own->child, format, name, metadata, size)) {
            own->table[0] = &own->child;
            s->n_children = 1;
            s->children = own->table;
        } else ok = 0;
    }
    PyObject *capsule = ok ? PyCapsule_New(s, SCHEMA, drop_schema) : PyErr_NoMemory();
    if (!capsule) {
        if (s->release) s->release(s);
        free(s);
    }
    return capsule;
}

/* arrow_array(address, pixels, four, hold): `hold` keeps the memory. */
static PyObject *arrow_array(PyObject *self, PyObject *args) {
    unsigned long long address;
    long long n;
    int four;
    PyObject *hold;
    (void)self;
    if (!PyArg_ParseTuple(args, "KLpO", &address, &n, &four, &hold)) return NULL;
    const void *data = n ? (const void *)(uintptr_t)address : NULL;
    ArrowArray *a = calloc(1, sizeof *a);
    if (!a) return PyErr_NoMemory();
    int ok = fill_array(a, n, four ? NULL : data, four ? 1 : 2, hold);
    if (ok && four) {
        ArrayOwned *own = a->private_data;
        if (fill_array(&own->child, n * 4, data, 2, hold)) {
            own->table[0] = &own->child;
            a->n_children = 1;
            a->children = own->table;
        } else ok = 0;
    }
    PyObject *capsule = ok ? PyCapsule_New(a, ARRAY, drop_array) : PyErr_NoMemory();
    if (!capsule) {
        if (a->release) a->release(a);
        free(a);
    }
    return capsule;
}

static PyObject *text_or_none(const char *s) { return s ? PyBytes_FromStringAndSize(s, (Py_ssize_t)__builtin_strlen(s)) : keep(NONE); }

/* arrow_look(schema capsule, array capsule) -> (format, format of the first child, children in the schema, length,
 * children in the array, length of the first one, buffers with the pixels, address, offset) */
static PyObject *arrow_look(PyObject *self, PyObject *args) {
    PyObject *one, *two, *r = PyTuple_New(9);
    (void)self;
    if (!r || !PyArg_ParseTuple(args, "OO", &one, &two)) return drop(&r), NULL;
    ArrowSchema *s = PyCapsule_GetPointer(one, SCHEMA);
    ArrowArray *a = s ? PyCapsule_GetPointer(two, ARRAY) : NULL;
    if (!a) return drop(&r), NULL;
    ArrowArray *in = a->n_children == 1 && a->children ? a->children[0] : NULL, *from = in ? in : a;
    PyObject *v[9] = {
        text_or_none(s->format), text_or_none(s->n_children > 0 && s->children ? s->children[0]->format : NULL),
        PyLong_FromLongLong(s->n_children), PyLong_FromLongLong(a->length), PyLong_FromLongLong(a->n_children),
        PyLong_FromLongLong(in ? in->length : -1), PyLong_FromLongLong(from->n_buffers),
        PyLong_FromUnsignedLongLong(from->n_buffers == 2 ? (uintptr_t)from->buffers[1] : 0), PyLong_FromLongLong(from->offset)};
    for (int i = 0; i < 9; i++) {
        if (!v[i]) drop(&r);
        else if (r) PyTuple_SetItem(r, i, v[i]);
        else Py_DecRef(v[i]);
    }
    return r;
}
