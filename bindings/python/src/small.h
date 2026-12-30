/* `fill`, `crop` and `paste` for small plain cases: a few rows copied or set. Reaching Python code for these
 * would cost several times the work itself. All else, errors included, is for the methods in `_core/paste.py`. */

enum { SMALL = 1 << 20 }; /* bytes; from here on, plans and threads pay */
static PyObject *image_type, *slow_fill;
/* ti_paste */
static int32_t (*paste_into)(uint32_t, uint64_t, const uint8_t *, uint64_t, uint64_t, const uint8_t *, uint64_t, uint64_t, uint8_t *, uint64_t,
                             uint64_t, uint64_t, uint64_t);

/* How a mask of this mode works, by the numbers of `core/ops/blend.blood`, or -1. */
static int mask_kind(Core *mask, int image) {
    static const int8_t kinds[] = {1, 2, -1, -1, -1, -1, -1, -1, -1, 3, -1, -1, -1, -1, -1, -1, 3, -1, 4, -1}; /* in the order of `MODES` */
    const Mode *m = mode_of(mask);
    int at = m ? (int)(m - modes) : 99;
    return at > 19 || (at == 9 && !image) ? -1 : kinds[at];
}

/* The colours of `getink` in `_core/ink.py` that need no thought. */
static int plain_ink(const Mode *m, PyObject *color, uint32_t *out) {
    int64_t v; /* an int for several bands is all four bytes at once */
    if (m->type == 0 && m->bands > 2 && IS(color, PyTuple_Type)) {
        Py_ssize_t n = tuple_size(color);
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
    if (!IS(t, PyTuple_Type) || tuple_size(t) != 4) return 0;
    for (int i = 0; i < 4; i++)
        if (!small_int(ITEM(t, i), v + i)) return 0;
    return 1;
}

static PyObject *call_all(PyObject *f, PyObject *const *args, Py_ssize_t n) {
    PyObject *all = PyTuple_New(n), *r = NULL;
    for (Py_ssize_t i = 0; all && i < n; i++) PyTuple_SetItem(all, i, keep(args[i]));
    if (all) r = PyObject_CallObject(f, all);
    drop(&all);
    return r;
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
    return call_all(slow_fill, args, n);
}

static PyObject *core_crop(PyObject *self, PyObject *const *args, Py_ssize_t n) {
    Core *c = (Core *)self;
    int64_t b[4];
    if (n != 1 || !c->buf || c->palette != NONE || !four_ints(args[0], b)) return by_python(self, PY_CROP, args, n);
    int64_t w = b[2] - b[0], h = b[3] - b[1];
    int64_t x0 = b[0] < 0 ? 0 : b[0], y0 = b[1] < 0 ? 0 : b[1], x1 = b[2] > c->xsize ? c->xsize : b[2], y1 = b[3] > c->ysize ? c->ysize : b[3];
    if (x1 <= x0 || y1 <= y0 || w >= SMALL || h >= SMALL || w * h * c->pixelsize >= SMALL ||
        (x0 == 0 && y0 == 0 && w == c->xsize && h == c->ysize))
        return by_python(self, PY_CROP, args, n);
    int whole = x1 - x0 == w && y1 - y0 == h; /* else the rest is black */
    PyObject *x = PyLong_FromLongLong(w), *y = PyLong_FromLongLong(h), *size = x && y ? PyTuple_New(2) : NULL;
    PyObject *new = size ? PyType_GenericAlloc(self->type, 0) : NULL;
    if (size) PyTuple_SetItem(size, 0, keep(x)), PyTuple_SetItem(size, 1, keep(y));
    if (new && !core_fill((Core *)new, c->mode, size, !whole, NULL, NULL)) drop(&new);
    drop(&x);
    drop(&y);
    drop(&size);
    if (new) {
        Core *to = (Core *)new;
        int px = c->pixelsize;
        copy_rows(block_ptr(to->buf) + (y0 - b[1]) * to->linesize + (x0 - b[0]) * px, to->linesize, block_ptr(c->buf) + y0 * c->linesize + x0 * px,
                  c->linesize, (x1 - x0) * px, y1 - y0);
    }
    return new;
}

/* paste(image or colour, box, mask). What reaches past the image is cut off. */
static PyObject *core_paste(PyObject *self, PyObject *const *args, Py_ssize_t n) {
    Core *c = (Core *)self, *mask = n == 3 && args[2] != NONE ? (Core *)args[2] : NULL;
    const Mode *m = mode_of(c);
    int64_t b[4];
    uint32_t ink;
    if (n < 2 || n > 3 || !m || !c->buf || c->buf->shares != 1 || !four_ints(args[1], b)) goto slow;
    int64_t w = b[2] - b[0], h = b[3] - b[1], sx = b[0] < 0 ? -b[0] : 0, sy = b[1] < 0 ? -b[1] : 0, px = c->pixelsize;
    int64_t x = b[0] + sx, y = b[1] + sy, wide = w - sx, high = h - sy;
    if (wide > c->xsize - x) wide = c->xsize - x;
    if (high > c->ysize - y) high = c->ysize - y;
    /* One thread copies as fast as several up to THREADS_PAY. */
    if (wide <= 0 || high <= 0 || wide * high * px >= (mask ? SMALL : THREADS_PAY)) goto slow;
    int image = args[0]->type == self->type, kind = 0;
    if (mask) {
        if (((PyObject *)mask)->type != self->type || !mask->buf || mask->buf == c->buf || mask->xsize != w || mask->ysize != h || px == 2 ||
            (kind = mask_kind(mask, image)) < 0)
            goto slow;
    }
    uint8_t *to = block_ptr(c->buf) + y * c->linesize + x * px;
    uint64_t room = (uint64_t)((high - 1) * c->linesize + wide * px);
    if (image) {
        Core *from = (Core *)args[0];
        if (!from->buf || from->buf == c->buf || from->pixelsize != px || from->xsize != w || from->ysize != h ||
            (!mask && wide == c->xsize && high == c->ysize)) /* sharing beats copying */
            goto slow;
        const uint8_t *p = block_ptr(from->buf) + sy * from->linesize + sx * px;
        if (!mask) copy_rows(to, c->linesize, p, from->linesize, wide * px, high);
        else if (paste_into(kind, (uint64_t)px, p, (uint64_t)((high - 1) * from->linesize + wide * px), (uint64_t)from->linesize,
                            block_ptr(mask->buf) + sy * mask->linesize + sx * mask->pixelsize,
                            (uint64_t)((high - 1) * mask->linesize + wide * mask->pixelsize), (uint64_t)mask->linesize, to, room,
                            (uint64_t)c->linesize, (uint64_t)wide, (uint64_t)high) != 1)
            goto slow;
        return keep(NONE);
    }
    if (px == 2 || !plain_ink(m, args[0], &ink)) goto slow;
    if (!mask) set_rows(to, c->linesize, wide, high, (int)px, ink);
    else if (fill(kind == 2 && m->alpha ? 5 : (uint32_t)kind, (uint64_t)px, px == 1 ? ink * 0x01010101u : ink,
                  block_ptr(mask->buf) + sy * mask->linesize + sx * mask->pixelsize,
                  (uint64_t)((high - 1) * mask->linesize + wide * mask->pixelsize), (uint64_t)mask->linesize, to, room, (uint64_t)c->linesize,
                  (uint64_t)wide, (uint64_t)high) != 1)
        goto slow;
    return keep(NONE);
slow:
    return by_python(self, PY_PASTE, args, n);
}
