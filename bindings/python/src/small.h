/* `fill`, `crop` and `paste` for small plain cases: a few rows copied or set. Reaching Python code for these
 * would cost several times the work itself. All else, errors included, is for the methods in `_core/paste.py`. */

enum { SMALL = 1 << 16 }; /* bytes; from here on, plans and threads pay */
static PyObject *image_type, *slow_fill;

/* The colours of `getink` in `_core/ink.py` that need no thought. */
static int plain_ink(const Mode *m, PyObject *color, uint32_t *out) {
    int64_t v; /* an int for several bands is all four bytes at once */
    if (m->type == 0 && m->bands > 2 && IS(color, PyTuple_Type)) {
        Py_ssize_t n = PyTuple_Size(color);
        if (n != 3 && n != 4) return 0;
        *out = n == 3 ? 255u << 24 : 0;
        for (Py_ssize_t i = 0; i < n; i++) {
            if (!small_int(ITEM(color, i), &v) || v < 0 || v > 255) return 0;
            *out |= (uint32_t)v << 8 * i;
        }
        return 1;
    }
    if (m->type == 0 && m->bands > 1) return small_int(color, &v) && (*out = (uint32_t)v, 1);
    if (m->bands != 1 || m->type > 1 || !small_int(color, &v) || v < 0 || v > 255) return 0;
    *out = (uint32_t)v;
    return 1;
}

static void set_rows(uint8_t *at, Py_ssize_t line, Py_ssize_t w, Py_ssize_t h, int px, uint32_t ink) {
    for (Py_ssize_t y = 0; y < h; y++, at += line) {
        if (px == 1) __builtin_memset(at, (int)ink, (size_t)w);
        else for (Py_ssize_t x = 0; x < w; x++) ((uint32_t *)at)[x] = ink;
    }
}

static void copy_rows(uint8_t *to, Py_ssize_t to_line, const uint8_t *from, Py_ssize_t from_line, Py_ssize_t row, Py_ssize_t h) {
    if (row == to_line && row == from_line) __builtin_memcpy(to, from, (size_t)(row * h));
    else for (Py_ssize_t y = 0; y < h; y++) __builtin_memcpy(to + y * to_line, from + y * from_line, (size_t)row);
}

static int four_ints(PyObject *t, int64_t *v) {
    if (!IS(t, PyTuple_Type) || PyTuple_Size(t) != 4) return 0;
    for (int i = 0; i < 4; i++)
        if (!small_int(ITEM(t, i), v + i)) return 0;
    return 1;
}

/* fill(mode, size, color) */
static PyObject *fill_image(PyObject *self, PyObject *const *args, Py_ssize_t n) {
    long long w, h;
    uint32_t ink;
    const Mode *m = n == 3 ? find_mode(args[0]) : NULL;
    (void)self;
    if (m && m->pixelsize != 2 && two_ints(args[1], &w, &h) && w >= 0 && h >= 0 && w < SMALL && h < SMALL &&
        w * h * m->pixelsize < SMALL && plain_ink(m, args[2], &ink)) {
        PyObject *new = PyType_GenericAlloc(image_type, 0);
        if (new && !core_fill((Core *)new, m->name, args[1], 0, NULL, NULL)) drop(&new);
        if (new) set_rows(((Core *)new)->buf->ptr, ((Core *)new)->linesize, w, h, m->pixelsize, ink);
        return new;
    }
    PyObject *all = PyTuple_New(n), *r = NULL;
    for (Py_ssize_t i = 0; all && i < n; i++) PyTuple_SetItem(all, i, keep(args[i]));
    if (all) r = PyObject_CallObject(slow_fill, all);
    drop(&all);
    return r;
}

static PyObject *core_crop(PyObject *self, PyObject *const *args, Py_ssize_t n) {
    Core *c = (Core *)self;
    int64_t b[4];
    if (n != 1 || !c->buf || c->palette != NONE || !four_ints(args[0], b)) return by_python(self, PY_CROP, args, n);
    int64_t w = b[2] - b[0], h = b[3] - b[1];
    if (b[0] < 0 || b[1] < 0 || w <= 0 || h <= 0 || b[2] > c->xsize || b[3] > c->ysize || w >= SMALL || h >= SMALL ||
        w * h * c->pixelsize >= SMALL || (w == c->xsize && h == c->ysize))
        return by_python(self, PY_CROP, args, n);
    PyObject *x = PyLong_FromLongLong(w), *y = PyLong_FromLongLong(h), *size = x && y ? PyTuple_New(2) : NULL;
    PyObject *new = size ? PyType_GenericAlloc(self->type, 0) : NULL;
    if (size) PyTuple_SetItem(size, 0, keep(x)), PyTuple_SetItem(size, 1, keep(y));
    if (new && !core_fill((Core *)new, c->mode, size, 0, NULL, NULL)) drop(&new);
    drop(&x);
    drop(&y);
    drop(&size);
    if (new) {
        Core *to = (Core *)new;
        copy_rows(to->buf->ptr, to->linesize, block_ptr(c->buf) + b[1] * c->linesize + b[0] * c->pixelsize, c->linesize, to->linesize, h);
    }
    return new;
}

static PyObject *core_paste(PyObject *self, PyObject *const *args, Py_ssize_t n) {
    Core *c = (Core *)self;
    const Mode *m = mode_of(c);
    int64_t b[4];
    uint32_t ink;
    if (n < 2 || n > 3 || (n == 3 && args[2] != NONE) || !m || !c->buf || c->buf->shares != 1 || !four_ints(args[1], b)) goto slow;
    int64_t w = b[2] - b[0], h = b[3] - b[1];
    if (b[0] < 0 || b[1] < 0 || w <= 0 || h <= 0 || b[2] > c->xsize || b[3] > c->ysize || w >= SMALL || h >= SMALL ||
        w * h * c->pixelsize >= SMALL)
        goto slow;
    if (args[0]->type == self->type) {
        Core *from = (Core *)args[0];
        if (!from->buf || from->buf == c->buf || from->pixelsize != c->pixelsize || from->xsize != w || from->ysize != h ||
            (w == c->xsize && h == c->ysize)) /* sharing beats copying */
            goto slow;
        uint8_t *p = block_ptr(from->buf);
        copy_rows(block_ptr(c->buf) + b[1] * c->linesize + b[0] * c->pixelsize, c->linesize, p, from->linesize, from->linesize, h);
        return keep(NONE);
    }
    if (c->pixelsize == 2 || !plain_ink(m, args[0], &ink)) goto slow;
    set_rows(block_ptr(c->buf) + b[1] * c->linesize + b[0] * c->pixelsize, c->linesize, w, h, c->pixelsize, ink);
    return keep(NONE);
slow:
    return by_python(self, PY_PASTE, args, n);
}

/* small(the class of images, Python's `fill`) */
static PyObject *small(PyObject *self, PyObject *args) {
    (void)self;
    if (!PyArg_ParseTuple(args, "OO", &image_type, &slow_fill)) return NULL;
    Py_IncRef(image_type);
    Py_IncRef(slow_fill);
    return keep(NONE);
}
