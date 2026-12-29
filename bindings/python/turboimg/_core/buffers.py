"""Pixel memory. Freed buffers are kept for reuse: a fresh 8 MB allocation costs about 2,000 page
faults, which is more than most kernels take to run."""
from __future__ import annotations

import ctypes

from .native import connector, lib
from .pyimages import THREADS_PAY, Lease

if connector is not None:
    Buffer, clear, held = connector.Buffer, connector.pool_clear, connector.pool_held
else:
    from .pyimages import Buffer, clear, held

__all__ = ["Buffer", "Lease", "clear", "copy", "held"]

# glibc hands freed memory back to the kernel until it has seen one big block freed. Without this, the
# engine's work buffers cost page faults on every call: 60 us for a blur that takes 10.
bytearray(1 << 24)


def copy(to: int, ptr: int, n: int) -> None:
    """memcpy, over several threads when that pays."""
    if n < THREADS_PAY:
        ctypes.memmove(to, ptr, n)
    else:
        lib.ti_paste(0, 1, ptr, n, 4096, None, 0, 0, to, n, 4096, 4096, n // 4096)
        done = n // 4096 * 4096
        ctypes.memmove(to + done, ptr + done, n - done)
