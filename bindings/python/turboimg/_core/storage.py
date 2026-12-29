"""Pillow's allocator settings and statistics.

Pillow splits an image into blocks of `block_size` and can pad its rows; turboimg always keeps one
tight block. The settings still change what callers can see: the counters, `isblock()`, and which
images refuse to export themselves to Arrow. So images made while a setting differs from the
default (or while someone reads the counters) carry a `Layout` saying what Pillow would have done.
Everyone else pays one attribute read.
"""
from __future__ import annotations

from . import buffers
from .native import connector

_DEFAULT = {"alignment": 1, "block_size": 16 << 20, "blocks_max": 0, "use_block_allocator": 0}
_settings = dict(_DEFAULT)
_COUNTERS = ("new_count", "allocated_blocks", "reused_blocks", "reallocated_blocks", "freed_blocks")
_stats = dict.fromkeys(_COUNTERS, 0)
_cached = 0
_counting = False
watching = False


class Layout:
    """How Pillow would have stored one image: `blocks` arena blocks, or a single malloc."""

    __slots__ = ("single", "tight", "blocks")

    def __init__(self, single: bool, tight: bool, blocks: int = 0):
        self.single, self.tight, self.blocks = single, tight, blocks

    def __del__(self):
        global _cached
        for _ in range(self.blocks):
            if _cached < _settings["blocks_max"]:
                _cached += 1
            else:
                _stats["freed_blocks"] += 1


# Memory of someone else's: nothing to count when it goes, so one of each is enough.
TIGHT, LOOSE = Layout(False, True), Layout(False, False)


def _blocks(linesize: int, h: int, alignment: int, block_size: int) -> tuple[int, int]:
    """(block count, padded row size)"""
    line = (linesize + alignment - 1) & -alignment
    if not linesize or not h:
        return 0, line
    lines = max(1, (block_size - (alignment - 1)) // line)
    return (h + lines - 1) // lines, line


def describe(linesize: int, h: int) -> Layout:
    global _cached
    _stats["new_count"] += 1
    if _settings["use_block_allocator"]:
        return Layout(True, True)
    n, line = _blocks(linesize, h, _settings["alignment"], _settings["block_size"])
    reused = min(n, _cached)
    _cached -= reused
    _stats["reused_blocks"] += reused
    _stats["allocated_blocks"] += n - reused
    return Layout(False, n <= 1 and (line == linesize or h <= 1), n)


def contiguous(im) -> bool:
    """True when Pillow would hold these rows back to back in one block."""
    if im.layout is not None:
        return im.layout.tight
    return _blocks(im.linesize, im.ysize, 1, _DEFAULT["block_size"])[0] <= 1


def _update() -> None:
    global watching
    watching = _counting or _settings != _DEFAULT
    if connector is not None:
        connector.watch(watching)


def get_stats() -> dict[str, int]:
    global _counting
    _counting = True
    _update()
    return {**_stats, "blocks_cached": _cached}


def reset_stats() -> None:
    global _counting
    _counting = True
    _update()
    _stats.update(dict.fromkeys(_COUNTERS, 0))


def _set(name: str, value: int) -> None:
    _settings[name] = value
    _update()


def get_alignment() -> int:
    return _settings["alignment"]


def get_block_size() -> int:
    return _settings["block_size"]


def get_blocks_max() -> int:
    return _settings["blocks_max"]


def get_use_block_allocator() -> int:
    return _settings["use_block_allocator"]


def set_alignment(alignment: int) -> None:
    if alignment < 1 or alignment > 128:
        raise ValueError("alignment should be from 1 to 128")
    if alignment & (alignment - 1):
        raise ValueError("alignment should be power of two")
    _set("alignment", alignment)


def set_block_size(block_size: int) -> None:
    if block_size <= 0:
        raise ValueError("block_size should be greater than 0")
    if block_size & 0xFFF:
        raise ValueError("block_size should be multiple of 4096")
    _set("block_size", block_size)


def set_blocks_max(blocks_max: int) -> None:
    if blocks_max < 0:
        raise ValueError("blocks_max should be greater than 0")
    _trim(blocks_max)
    _set("blocks_max", blocks_max)


def set_use_block_allocator(use_block_allocator: int) -> None:
    _set("use_block_allocator", int(bool(use_block_allocator)))


def _trim(keep: int) -> None:
    global _cached
    if _cached > keep:
        _stats["freed_blocks"] += _cached - keep
        _cached = keep


def clear_cache(i: int = 0) -> None:
    """Pillow keeps `i` blocks; ours lets go of every pooled buffer when none are wanted."""
    _trim(i)
    if i <= 0:
        buffers.clear()


def install(cls, module) -> None:
    for f in (get_stats, reset_stats, get_alignment, get_block_size, get_blocks_max, get_use_block_allocator,
              set_alignment, set_block_size, set_blocks_max, set_use_block_allocator, clear_cache):
        setattr(module, f.__name__, f)
