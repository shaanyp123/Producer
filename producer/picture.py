"""Telling on this PC, for free, whether the stream's picture has changed.

The watcher used to skip a look only when a new picture was identical to the
last one down to the last byte, which a live picture never is. This compares
a tiny copy instead (a few dozen pixels across), tile by tile, so camera
grain and a ticking clock count as "the same" while a window opening, a scene
changing or something appearing in one corner counts as "changed".

Nothing here needs anything installed: a tiny PNG from OBS is read with what
Python already has. Nothing leaves the PC.
"""

from __future__ import annotations

import struct
import zlib

TILES_ACROSS = 8
TILES_DOWN = 6
MAX_PIXELS = 200 * 200   # this is only ever used on a tiny copy

_CHANNELS = {0: 1, 2: 3, 4: 2, 6: 4}   # PNG colour type -> values per pixel


class Thumbnail:
    """A tiny grey copy of a picture: brightness 0 to 255 for each pixel."""

    def __init__(self, width: int, height: int, grey: bytes) -> None:
        self.width, self.height, self.grey = width, height, grey


def read_png(data: bytes) -> Thumbnail | None:
    """Read a small PNG into a grey thumbnail. None if it isn't one we can read."""
    try:
        if not data or data[:8] != b"\x89PNG\r\n\x1a\n":
            return None
        position, header, packed = 8, None, b""
        while position + 8 <= len(data):
            length, kind = struct.unpack(">I4s", data[position:position + 8])
            body = data[position + 8:position + 8 + length]
            position += 12 + length
            if kind == b"IHDR":
                header = struct.unpack(">IIBBBBB", body)
            elif kind == b"IDAT":
                packed += body
            elif kind == b"IEND":
                break
        if header is None:
            return None
        width, height, depth, colour, _, _, interlace = header
        if depth != 8 or colour not in _CHANNELS or interlace or not 0 < width * height <= MAX_PIXELS:
            return None
        channels = _CHANNELS[colour]
        row_bytes = width * channels
        raw = zlib.decompress(packed)
        if len(raw) != height * (row_bytes + 1):
            return None
        grey = bytearray(width * height)
        previous = bytearray(row_bytes)
        for y in range(height):
            start = y * (row_bytes + 1)
            style = raw[start]
            row = bytearray(raw[start + 1:start + 1 + row_bytes])
            if style == 1:        # each value is stored as the difference from the one to its left
                for i in range(channels, row_bytes):
                    row[i] = (row[i] + row[i - channels]) & 255
            elif style == 2:      # ... from the one above
                for i in range(row_bytes):
                    row[i] = (row[i] + previous[i]) & 255
            elif style == 3:      # ... from the average of left and above
                for i in range(row_bytes):
                    left = row[i - channels] if i >= channels else 0
                    row[i] = (row[i] + ((left + previous[i]) >> 1)) & 255
            elif style == 4:      # ... from whichever of left, above, upper-left is closest
                for i in range(row_bytes):
                    left = row[i - channels] if i >= channels else 0
                    up = previous[i]
                    corner = previous[i - channels] if i >= channels else 0
                    guess = left + up - corner
                    a, b, c = abs(guess - left), abs(guess - up), abs(guess - corner)
                    row[i] = (row[i] + (left if a <= b and a <= c else up if b <= c else corner)) & 255
            elif style != 0:
                return None
            for x in range(width):
                i = x * channels
                if channels >= 3:
                    grey[y * width + x] = (row[i] * 77 + row[i + 1] * 150 + row[i + 2] * 29) >> 8
                else:
                    grey[y * width + x] = row[i]
            previous = row
        return Thumbnail(width, height, bytes(grey))
    except (struct.error, zlib.error, IndexError, ValueError):
        return None


def biggest_change(before: Thumbnail | None, after: Thumbnail | None) -> float:
    """How different two thumbnails are, 0 to 255, judged by the tile that changed most.

    Judging by the most-changed tile (not the whole picture's average) means a
    small thing appearing in one corner still counts. Different sizes, or a
    missing picture, count as completely different.
    """
    if before is None or after is None or (before.width, before.height) != (after.width, after.height):
        return 255.0
    width, height = after.width, after.height
    across, down = min(TILES_ACROSS, width), min(TILES_DOWN, height)
    totals = [0] * (across * down)
    counts = [0] * (across * down)
    a, b = before.grey, after.grey
    for y in range(height):
        tile_row = (y * down // height) * across
        offset = y * width
        for x in range(width):
            tile = tile_row + x * across // width
            totals[tile] += abs(a[offset + x] - b[offset + x])
            counts[tile] += 1
    return max(total / count for total, count in zip(totals, counts) if count)
