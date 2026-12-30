/* `getbbox`, `getcolors`, `split`, `merge` and nearest `resize` for small images: the engine works, this saves the way there.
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

static int32_t (*merge_into)(const uint8_t *, uint64_t, const uint8_t *, uint64_t, const uint8_t *, uint64_t, const uint8_t *, uint64_t,
                             uint64_t, uint64_t, uint8_t *, uint64_t);
static PyObject *slow_merge;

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
    uint64_t size = (uint64_t)(c->linesize * c->ysize), look = size < 1 << 16 ? size : 1 << 14;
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
    if (n < 2 || n > 3 || !c->buf || c->xsize < 1 || c->ysize < 1 || c->palette != NONE || !small_int(args[1], &filter) || filter || !two_ints(args[0], &w, &h) ||
        w < 1 || h < 1 || w >= SMALL || h >= SMALL || w * h * c->pixelsize >= SMALL)
        goto slow;
    if (n == 3) {
        if (!IS(args[2], PyTuple_Type) || tuple_size(args[2]) != 4) goto slow;
        for (int i = 0; i < 4; i++)
            if (!as_double(ITEM(args[2], i), box + i)) goto slow;
            else box[i] = (double)(float)box[i]; /* as Pillow keeps them */
    }
    double bw = (float)(box[2] - box[0]), bh = (float)(box[3] - box[1]); /* C subtracts floats */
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

/* merge(mode, *bands) */
static PyObject *merge_images(PyObject *self, PyObject *const *args, Py_ssize_t n) {
    const Mode *m = n >= 3 && n <= 5 ? find_mode(args[0]) : NULL;
    const uint8_t *px[4] = {NULL, NULL, NULL, NULL};
    uint64_t size[4] = {0, 0, 0, 0};
    PyObject *new = NULL;
    (void)self;
    if (!m || m->type || m->bands != n - 1 || m->palette) goto slow;
    Core *first = (Core *)args[1];
    for (int i = 0; i < n - 1; i++) {
        Core *c = (Core *)args[i + 1];
        if (((PyObject *)c)->type != image_type || !is_small(c) || c->pixelsize != 1 || c->palette != NONE || c->xsize != first->xsize ||
            c->ysize != first->ysize || c->linesize * c->ysize >= SMALL / 4)
            goto slow;
        px[i] = block_ptr(c->buf);
        size[i] = (uint64_t)(c->linesize * c->ysize);
    }
    new = PyType_GenericAlloc(image_type, 0);
    if (new && !core_fill((Core *)new, m->name, first->size, 0, NULL, NULL)) drop(&new);
    if (!new) return NULL;
    if (merge_into(px[0], size[0], px[1], size[1], px[2], size[2], px[3], size[3], (uint64_t)(n - 1), size[0], ((Core *)new)->buf->ptr,
                   size[0] * 4) == 1)
        return new;
    drop(&new);
slow:
    return call_all(slow_merge, args, n);
}

/* small(the class of images, Python's `fill` and `merge`, addresses of ti_bbox, ti_getcolors, ti_split, ti_nearest, ti_merge and ti_paste) */
static PyObject *small(PyObject *self, PyObject *args) {
    unsigned long long a, b, c, d, e, f;
    (void)self;
    if (!PyArg_ParseTuple(args, "OOOKKKKKK", &image_type, &slow_fill, &slow_merge, &a, &b, &c, &d, &e, &f)) return NULL;
    Py_IncRef(image_type);
    Py_IncRef(slow_fill);
    Py_IncRef(slow_merge);
    *(void **)&box_of = (void *)(uintptr_t)a;
    *(void **)&colors_of = (void *)(uintptr_t)b;
    *(void **)&split_into = (void *)(uintptr_t)c;
    *(void **)&nearest_to = (void *)(uintptr_t)d;
    *(void **)&merge_into = (void *)(uintptr_t)e;
    *(void **)&paste_into = (void *)(uintptr_t)f;
    return keep(NONE);
}
