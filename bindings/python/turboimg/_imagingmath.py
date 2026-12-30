"""Replaces Pillow's `_imagingmath` C module: the arithmetic behind ImageMath.

Pillow evaluates `a * 2 + b` one operator at a time, and each writes a whole 32-bit image. Here
ImageMath builds a `Node` per operator, and the engine runs the finished expression in one pass over
the pixels, so only the inputs and the result touch memory.
"""
from __future__ import annotations

import ctypes
from ctypes import c_float, c_uint32

from ._core.buffers import Buffer
from ._core.image import ImagingCore
from ._core.native import check, lib

# Instruction codes from core/ops/mathops.blood.
_BINARY = ("add", "sub", "diff", "mul", "div", "mod", "min", "max", "pow", "and", "or", "xor", "lshift", "rshift",
           "eq", "ne", "lt", "le", "gt", "ge")
_UNARY = {"abs": 20, "neg": 21, "invert": 22}
_INT_ONLY = {"and", "or", "xor", "lshift", "rshift", "invert"}
_TO_F32, _TO_I32, _CLIP_I32, _CLIP_F32, _LOAD8, _LOAD32 = 64, 65, 66, 67, 72, 73
_REGISTERS, _INPUTS, _LONGEST = 16, 4, 64


class _Op:
    """What `add_I` and the others are: Pillow has a capsule with a function pointer here."""

    __slots__ = ("name", "code", "arity")

    def __init__(self, name: str, code: int, arity: int):
        self.name, self.code, self.arity = name, code, arity

    def __repr__(self) -> str:
        return f"<ImageMath operator {self.name}>"


for _i, _name in [*enumerate(_BINARY), *((c, n) for n, c in _UNARY.items())]:
    _arity = 1 if _name in _UNARY else 2
    globals()[_name + "_I"] = _Op(_name + "_I", _i, _arity)
    if _name not in _INT_ONLY:
        globals()[_name + "_F"] = _Op(_name + "_F", _i + 32, _arity)


def _run(code, consts, inputs, reg: int, px: int, n: int, dst: int) -> None:
    args = []
    for i in range(_INPUTS):
        args += (inputs[i].buf.ptr, inputs[i].nbytes) if i < len(inputs) else (None, 0)
    check(lib.ti_math(n, (c_uint32 * len(code))(*code), len(code), (c_uint32 * len(consts))(*consts), len(consts),
                      reg, px, *args, dst, n * px))


def _expect(op, arity: int) -> None:
    if not isinstance(op, _Op) or op.arity != arity:
        raise TypeError(f"Expected 'Pillow Math {'unary' if arity == 1 else 'binary'} func' Capsule")


def _apply(op, arity: int, out, *ims) -> None:
    _expect(op, arity)
    for im in (out, *ims):
        if not isinstance(im, ImagingCore):
            raise TypeError("Expected 'Pillow Imaging' Capsule")
    if any(im.size != out.size or im.pixelsize != 4 for im in (out, *ims)):
        raise ValueError("images do not match")
    if not out.nbytes:
        return
    code = [_LOAD32 | i << 8 | i << 16 for i in range(arity)]
    code.append(op.code | (arity - 1) << 24)
    ptr = out.wptr()
    if any(im.buf is out.buf for im in ims):  # the engine's input and output must not overlap
        spare = Buffer(out.nbytes)
        _run(code, (), ims, 0, 4, out.nbytes // 4, spare.ptr)
        ctypes.memmove(ptr, spare.ptr, out.nbytes)
    else:
        _run(code, (), ims, 0, 4, out.nbytes // 4, ptr)


def unop(op, out, im1) -> None:
    _apply(op, 1, out, im1)


def binop(op, out, im1, im2) -> None:
    _apply(op, 2, out, im1, im2)


def number_bits(mode: str, value) -> int | None:
    """The 32 bits a plain number has as a pixel, or None for anything out of the ordinary."""
    if mode == "I":
        return value & 0xFFFFFFFF if type(value) is int and -(2**31) <= value < 2**31 else None
    if type(value) is float or type(value) is int and -(2**31) <= value < 2**31:
        return c_uint32.from_buffer(c_float(value)).value
    return None


def pixel_bits(core: ImagingCore) -> int:
    """The bits of the first pixel."""
    return c_uint32.from_address(core.buf.ptr).value


class Node:
    """A value in an expression: pixels we have (`core`), a constant (`bits`), or an instruction over
    other nodes. `mode` is "I", "F", or "L" for whole numbers in 0..255."""

    __slots__ = ("mode", "size", "core", "bits", "code", "args", "length")

    def __init__(self, mode, size, core=None, bits=None, code=None, args=()):
        self.mode, self.size, self.core, self.bits, self.code, self.args = mode, size, core, bits, code, args
        self.length = 1
        for a in args:
            self.length += a.length
        if self.length > _LONGEST:  # keeps programs short when a loop builds the expression
            for a in args:
                a.pixels()
            self.length = 1 + len(args)

    @staticmethod
    def of(core: ImagingCore) -> Node:
        """`core` as it is now. A later write to it splits the shared buffer and doesn't show here."""
        return Node("L" if core.pixelsize == 1 else core.mode, core.size, core=core.copy())

    def convert(self, mode: str) -> Node:
        if mode == self.mode:
            return self
        code = {"IF": _TO_F32, "LF": _TO_F32, "FI": _TO_I32, "IL": _CLIP_I32, "FL": _CLIP_F32, "LI": None}[self.mode + mode]
        return Node(mode, self.size, code=code, args=(self,))

    def crop(self, size) -> Node:
        if size == self.size:
            return self
        if self.bits is not None:
            return Node(self.mode, size, bits=self.bits)
        return Node(self.mode, size, core=self.pixels().crop((0, 0, *size)))

    def pixels(self) -> ImagingCore:
        """Computes the node, once."""
        if self.core is None:
            out = ImagingCore(self.mode, self.size, zero=False)
            if out.nbytes:
                try:
                    code, consts, inputs, reg = _compile(self)
                except _TooBig:
                    for a in self.args:
                        a.pixels()
                    code, consts, inputs, reg = _compile(self)
                _run(code, consts, inputs, reg, out.pixelsize, out.xsize * out.ysize, out.buf.ptr)
            self.core, self.code, self.args, self.length = out, None, (), 1
        return self.core


class _TooBig(Exception):
    """The expression needs more registers or inputs than the engine has."""


def _compile(root: Node):
    """`(code, consts, inputs, result register)` for the engine."""
    if len(root.args) == 2 and root.args[0].core is not None and root.args[1].core is not None:  # the usual case
        a, b = (x.core for x in root.args)
        return [(_LOAD8 if a.pixelsize == 1 else _LOAD32), (_LOAD8 if b.pixelsize == 1 else _LOAD32) | 1 << 8 | 1 << 16,
                root.code | 2 << 8 | 1 << 24], (), (a, b), 2
    # Arguments before their users. No recursive closure: it would be a reference cycle that keeps
    # megabytes of pixels alive until the collector runs.
    order, uses, seen, stack = [], {id(root): 1}, set(), [(root, False)]
    while stack:
        node, ready = stack.pop()
        if ready:
            order.append(node)
        elif id(node) not in seen:
            seen.add(id(node))
            stack.append((node, True))
            if node.core is None:
                for a in node.args:
                    uses[id(a)] = uses.get(id(a), 0) + 1
                    stack.append((a, False))
    code, consts, inputs, slots, reg = [], [], [], {}, {}
    # Constants keep their register through every tile, so they take theirs first.
    for node in order:
        if node.bits is not None:
            if node.bits not in slots:
                slots[node.bits] = len(slots)
                consts += slots[node.bits], node.bits
            reg[id(node)] = slots[node.bits]
    free = list(range(_REGISTERS - 1, len(slots) - 1, -1))
    for node in order:
        if node.bits is not None:
            continue
        a = [reg[id(x)] for x in node.args] if node.core is None else ()
        for x in node.args if node.core is None else ():
            uses[id(x)] -= 1
            if not uses[id(x)] and x.bits is None:
                free.append(reg[id(x)])
        if not free:
            raise _TooBig
        d = reg[id(node)] = free.pop()
        if node.core is not None:
            if len(inputs) == _INPUTS:
                raise _TooBig
            code.append((_LOAD8 if node.core.pixelsize == 1 else _LOAD32) | d << 8 | len(inputs) << 16)
            inputs.append(node.core)
        elif node.code is not None:
            code.append(node.code | d << 8 | a[0] << 16 | a[-1] << 24)
        elif d != a[0]:  # L to I changes nothing but the name
            code.append(9 | d << 8 | a[0] << 16 | a[0] << 24)  # x & x
    return code, consts, inputs, reg[id(root)]


def operation(op: _Op, mode: str, *args: Node) -> Node:
    _expect(op, len(args))
    return Node(mode, args[0].size, code=op.code, args=args)
