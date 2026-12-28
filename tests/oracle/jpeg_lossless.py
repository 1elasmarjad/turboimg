"""A small lossless JPEG (SOF3) writer, since Pillow can't make files to test the reader with."""
from __future__ import annotations


def write(planes, w, h, sampling, predictor=1, drop=0, restart_rows=0, interleaved=True, ids=None, adobe=None, jfif=False) -> bytes:
    """`planes` are lists of rows, already the size their `sampling` (h, v) asks for."""
    n = len(planes)
    ids = ids or range(1, n + 1)
    mh, mv = max(s[0] for s in sampling), max(s[1] for s in sampling)
    across, down = -(-w // mh), -(-h // mv)
    out = bytearray(b"\xff\xd8")

    def segment(code, body):
        out.extend(bytes((0xFF, code)) + (len(body) + 2).to_bytes(2, "big") + bytes(body))

    if jfif:
        segment(0xE0, b"JFIF\0\1\1\0\0\1\0\1\0\0")
    if adobe is not None:
        segment(0xEE, b"Adobe\0\x64\0\0\0\0" + bytes((adobe,)))
    segment(0xC3, bytes((8, h >> 8, h & 255, w >> 8, w & 255, n)) + b"".join(bytes((i, a << 4 | b, 0)) for i, (a, b) in zip(ids, sampling)))
    # Every size from 0 to 16 as a five-bit code.
    segment(0xC4, bytes((0, 0, 0, 0, 0, 17)) + bytes(11) + bytes(range(17)))
    for scan in ([range(n)] if interleaved else [[i] for i in range(n)]):
        alone = len(scan) == 1
        sizes = []
        for i in scan:
            a, b = sampling[i]
            sizes.append((-(-w * a // mh), -(-h * b // mv)))
        cols, rows = sizes[0] if alone else (across, down)
        if restart_rows:
            segment(0xDD, (restart_rows * cols).to_bytes(2, "big"))
        segment(0xDA, bytes((len(scan),)) + b"".join(bytes((ids[i], 0)) for i in scan) + bytes((predictor, 0, drop)))
        bits, count = 0, 0

        def put(value, size):
            nonlocal bits, count
            bits, count = bits << size | value, count + size
            while count >= 8:
                byte = bits >> count - 8 & 255
                out.append(byte)
                if byte == 255:
                    out.append(0)
                count -= 8
            bits &= (1 << count) - 1

        def flush():
            if count:
                put((1 << 8 - count) - 1, 8 - count)

        marks = 0
        first = {i: True for i in scan}
        for my in range(rows):
            if restart_rows and my and my % restart_rows == 0:
                flush()
                out.extend((0xFF, 0xD0 + marks % 8))
                marks += 1
                # The guess starts over in the rows of this group, which end up in one step of the reader.
                first = {i: True for i in scan}
            for mx in range(cols):
                for slot, i in enumerate(scan):
                    a, b = (1, 1) if alone else sampling[i]
                    pw, ph = sizes[slot]
                    get = lambda x, y: planes[i][min(y, ph - 1)][min(x, pw - 1)] >> drop
                    for dy in range(b):
                        for dx in range(a):
                            x, y = mx * a + dx, my * b + dy
                            fresh = first[i] and dy == 0
                            if x == 0:
                                guess = 1 << 7 - drop if fresh else get(0, y - 1)
                            else:
                                A = get(x - 1, y)
                                B, C = (0, 0) if fresh else (get(x, y - 1), get(x - 1, y - 1))
                                guess = A if fresh else (A, B, C, A + B - C, A + (B - C >> 1), B + (A - C >> 1), A + B >> 1)[(predictor - 1) % 7]
                            if x >= pw or y >= ph:
                                d = 0
                            else:
                                d = get(x, y) - guess
                            size = abs(d).bit_length()
                            put(size, 5)
                            if size:
                                put(d if d > 0 else d + (1 << size) - 1, size)
            first = {i: False for i in scan}
        flush()
    out += b"\xff\xd9"
    return bytes(out)
