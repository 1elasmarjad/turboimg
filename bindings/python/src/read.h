/* `getbbox`, `getcolors`, `split` and nearest `resize` for small images: the engine works, this saves the way there.
 * Big images, waiting plans and errors are for the Python methods of the same names. */

static int32_t (*box_of)(const uint8_t *, uint64_t, uint64_t, uint64_t, uint64_t, uint32_t, uint32_t *, uint64_t);
static int32_t (*colors_of)(const uint8_t *, uint64_t, uint32_t, uint64_t, uint64_t, uint64_t *, uint64_t, uint64_t *, uint64_t);
static int32_t (*split_into)(const uint8_t *, uint64_t, uint64_t, uint64_t, uint64_t, uint32_t, uint8_t *, uint64_t);

static inline int as_double(PyObject *o, double *out) {
    int64_t v;
    if (IS(o, PyFloat_Type)) return *out = PyFloat_AsDouble(o), 1;
    if (!small_int(o, &v)) return 0;
    *out = (double)v;
    return 1;
}

static int32_t (*nearest_to)(const uint8_t *, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, const uint8_t *, uint64_t, uint8_t *,
                             uint64_t, uint64_t, uint64_t);

static int is_small(Core *c) { return c->buf && c->xsize > 0 && c->ysize > 0 && c->linesize * c->ysize < SMALL; }

static PyObject *core_getbbox(PyObject *self, PyObject *const *args, Py_ssize_t n) {
    Core *c = (Core *)self;
    const Mode *m = mode_of(c);
    int alpha = n == 0 || args[0] == &_Py_TrueStruct;
    uint32_t box[4];
    if (n > 1 || !m || !is_small(c) || (!alpha && args[0] != &_Py_FalseStruct)) return by_python(self, PY_GETBBOX, args, n);
    uint32_t mask = m->bands == 3 ? 0xffffff : alpha && m->alpha ? 0xff000000 : 0xffffffff;
    uint64_t size = (uint64_t)(c->linesize * c->ysize);
    if (box_of(block_ptr(c->buf), size, (uint64_t)c->linesize, (uint64_t)c->ysize, (uint64_t)c->pixelsize, mask, box, 4) != 1)
        return by_python(self, PY_GETBBOX, args, n);
    if (!box[3]) return keep(NONE);
    PyObject *r = PyTuple_New(4);
    for (int i = 0; r && i < 4; i++) {
        PyObject *v = PyLong_FromLong((long)box[i]);
        if (!v) drop(&r);
        else PyTuple_SetItem(r, i, v);
    }
    return r;
}

static PyObject *core_getcolors(PyObject *self, PyObject *const *args, Py_ssize_t n) {
    Core *c = (Core *)self;
    const Mode *m = mode_of(c);
    int64_t limit;
    uint64_t found = 0, out[256], table = 4; /* the length of Pillow's hash table, which decides the order */
    if (n != 1 || !m || m->type || m->bands < 2 || !c->buf || !small_int(args[0], &limit) || limit < 1 || limit > 256)
        return by_python(self, PY_GETCOLORS, args, n);
    while (table <= (uint64_t)limit) table *= 2;
    uint32_t mask = m->bands == 3 ? 0xffffff : 0xffffffff;
    /* A photo's first rows already have too many. */
    uint64_t size = (uint64_t)(c->linesize * c->ysize), look = size < SMALL ? size : SMALL / 4;
    if (!size) return by_python(self, PY_GETCOLORS, args, n);
    if (colors_of(block_ptr(c->buf), look, mask, (uint64_t)limit, table, out, 256, &found, 1) != 1)
        return by_python(self, PY_GETCOLORS, args, n);
    if (found > (uint64_t)limit) return keep(NONE);
    if (look != size) return by_python(self, PY_GETCOLORS, args, n);
    PyObject *all = PyList_New((Py_ssize_t)found);
    for (uint64_t i = 0; all && i < found; i++) {
        PyObject *count = PyLong_FromLong((long)(out[i] >> 32)), *color = PyTuple_New(m->bands), *pair = PyTuple_New(2);
        if (!count || !color || !pair) {
            drop(&count);
            drop(&color);
            drop(&pair);
            drop(&all);
            break;
        }
        for (int b = 0; b < m->bands; b++)
            PyTuple_SetItem(color, b, keep(byte_ints[out[i] >> 8 * (m->bands == 2 ? 3 * b : b) & 255]));
        PyTuple_SetItem(pair, 0, count);
        PyTuple_SetItem(pair, 1, color);
        PyList_SetItem(all, (Py_ssize_t)i, pair);
    }
    return all;
}

static PyObject *core_split(PyObject *self, PyObject *const *args, Py_ssize_t n) {
    Core *c = (Core *)self;
    const Mode *m = mode_of(c);
    if (n || !m || m->type || m->bands < 2 || !is_small(c)) return by_python(self, PY_SPLIT, args, n);
    const uint8_t *from = block_ptr(c->buf);
    uint64_t count = (uint64_t)(c->xsize * c->ysize);
    PyObject *all = PyTuple_New(m->bands);
    /* All bands go into one block in one pass; each image is a window onto its part. */
    uint64_t gap = (count + 63) & ~(uint64_t)63;
    Block *planes = all ? block_new((Py_ssize_t)(gap * (uint64_t)m->bands), 0) : NULL;
    uint32_t picks = m->bands == 2 ? 0x0300 : 0x03020100;
    if (!planes) return drop(&all), NULL;
    if (split_into(from, count * 4, count, (uint64_t)m->bands, gap, picks & (m->bands == 3 ? 0xffffff : 0xffffffff), planes->ptr,
                   gap * (uint64_t)m->bands) != 1) {
        Py_DecRef((PyObject *)planes);
        drop(&all);
        return by_python(self, PY_SPLIT, args, n);
    }
    for (int i = 0; all && i < m->bands; i++) {
        Block *part = part_of(planes, (Py_ssize_t)(gap * (uint64_t)i), (Py_ssize_t)count);
        PyObject *band = part ? PyType_GenericAlloc(self->type, 0) : NULL;
        if (band && !core_fill((Core *)band, byte_mode, c->size, 0, (PyObject *)part, NULL)) drop(&band);
        if (part) Py_DecRef((PyObject *)part);
        if (!band) drop(&all);
        else PyTuple_SetItem(all, i, band);
    }
    Py_DecRef((PyObject *)planes);
    return all;
}

/* resize(size, resample, box) */
static PyObject *core_resize(PyObject *self, PyObject *const *args, Py_ssize_t n) {
    Core *c = (Core *)self;
    long long w, h;
    int64_t filter;
    double box[4] = {0, 0, (double)c->xsize, (double)c->ysize};
    if (n < 2 || n > 3 || !is_small(c) || c->palette != NONE || !small_int(args[1], &filter) || filter || !two_ints(args[0], &w, &h) ||
        w < 1 || h < 1 || w >= SMALL || h >= SMALL || w * h * c->pixelsize >= SMALL)
        goto slow;
    if (n == 3) {
        if (!IS(args[2], PyTuple_Type) || PyTuple_Size(args[2]) != 4) goto slow;
        for (int i = 0; i < 4; i++)
            if (!as_double(ITEM(args[2], i), box + i)) goto slow;
            else box[i] = (double)(float)box[i]; /* as Pillow keeps them */
    }
    double bw = box[2] - box[0], bh = box[3] - box[1];
    if (!(box[0] >= 0 && box[1] >= 0 && box[2] <= (double)c->xsize && box[3] <= (double)c->ysize && bw >= 0 && bh >= 0) ||
        (bw == (double)w && bh == (double)h)) /* a crop, perhaps */
        goto slow;
    PyObject *new = PyType_GenericAlloc(self->type, 0);
    if (new && !core_fill((Core *)new, c->mode, args[0], 0, NULL, NULL)) drop(&new);
    if (!new) return NULL;
    Core *to = (Core *)new;
    double map[4] = {bw / (double)w, box[0], bh / (double)h, box[1]};
    if (nearest_to(block_ptr(c->buf), (uint64_t)(c->linesize * c->ysize), (uint64_t)c->xsize, (uint64_t)c->ysize, (uint64_t)c->pixelsize,
                   (uint64_t)c->linesize, (const uint8_t *)map, 32, to->buf->ptr, (uint64_t)(to->linesize * h), (uint64_t)w, (uint64_t)h) == 1)
        return new;
    drop(&new);
slow:
    return by_python(self, PY_RESIZE, args, n);
}

/* small(the class of images, Python's `fill`, addresses of ti_bbox, ti_getcolors, ti_split and ti_nearest) */
static PyObject *small(PyObject *self, PyObject *args) {
    unsigned long long a, b, c, d;
    (void)self;
    if (!PyArg_ParseTuple(args, "OOKKKK", &image_type, &slow_fill, &a, &b, &c, &d)) return NULL;
    Py_IncRef(image_type);
    Py_IncRef(slow_fill);
    *(void **)&box_of = (void *)(uintptr_t)a;
    *(void **)&colors_of = (void *)(uintptr_t)b;
    *(void **)&split_into = (void *)(uintptr_t)c;
    *(void **)&nearest_to = (void *)(uintptr_t)d;
    return keep(NONE);
}
