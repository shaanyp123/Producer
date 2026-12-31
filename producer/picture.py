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
MAX_PIXELS = 480 * 320   # this is only ever used on a small copy

_CHANNELS = {0: 1, 2: 3, 4: 2, 6: 4}   # PNG colour type -> values per pixel


class Thumbnail:
    """A tiny grey copy of a picture: brightness 0 to 255 for each pixel."""

    def __init__(self, width: int, height: int, grey: bytes, colour: bytes | None = None) -> None:
        self.width, self.height, self.grey = width, height, grey
        self.colour = colour     # red, green, blue for each pixel, when the picture had colour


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
        colour = bytearray(width * height * 3) if channels >= 3 else None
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
            if colour is not None:
                red, green, blue = row[0::channels], row[1::channels], row[2::channels]
                start = y * width * 3
                colour[start:start + width * 3:3] = red
                colour[start + 1:start + width * 3:3] = green
                colour[start + 2:start + width * 3:3] = blue
                grey[y * width:(y + 1) * width] = bytes((r * 77 + g * 150 + b * 29) >> 8 for r, g, b in zip(red, green, blue))
            else:
                grey[y * width:(y + 1) * width] = row[0::channels]
            previous = row
        return Thumbnail(width, height, bytes(grey), bytes(colour) if colour is not None else None)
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


# ---- the control panel's marker ---------------------------------------------
#
# The control panel carries a thin strip of coloured blocks along its top edge,
# in a fixed order. Producer made that page, so spotting it in a picture of the
# stream is a matter of finding that exact order of colours in one row. No
# reading and no guessing: it either is there or it is not.

PANEL_MARKER = "GRWRGWGRWGWRGWRWGR"   # green, red, white blocks of equal width; the same list is in web/panel.html
MARKER_RUN = 6                   # this many blocks in a row, in the right order, is the panel and nothing else


def _block_colour(red: int, green: int, blue: int) -> str:
    if green >= 90 and green * 2 >= red * 3 and green * 2 >= blue * 3:
        return "G"
    if red >= 90 and red * 5 >= green * 9 and red * 5 >= blue * 9:
        return "R"
    if min(red, green, blue) >= 110 and max(red, green, blue) - min(red, green, blue) <= 40:
        return "W"
    return "."


def shows_panel_marker(picture: Thumbnail | None) -> bool:
    """True if the control panel's strip of coloured blocks is in this picture."""
    if picture is None or picture.colour is None:
        return False
    width, data = picture.width, picture.colour
    for y in range(picture.height):
        row = data[y * width * 3:(y + 1) * width * 3]
        runs: list[list] = []            # [colour, how many pixels]
        for x in range(width):
            kind = _block_colour(row[x * 3], row[x * 3 + 1], row[x * 3 + 2])
            if runs and runs[-1][0] == kind:
                runs[-1][1] += 1
            else:
                runs.append([kind, 1])
        # Where two blocks meet, a shrunken picture has a pixel or two of mixed colour. Skip those.
        blocks: list[list] = []
        for kind, length in runs:
            if kind == "." and length <= 2:
                continue
            if blocks and blocks[-1][0] == kind and kind != ".":
                blocks[-1][1] += length
            else:
                blocks.append([kind, length])
        letters = "".join(kind for kind, _ in blocks)
        for start in range(len(PANEL_MARKER) - MARKER_RUN + 1):
            wanted = PANEL_MARKER[start:start + MARKER_RUN]
            at = letters.find(wanted)
            while at != -1:
                sizes = [length for _, length in blocks[at:at + MARKER_RUN]]
                if min(sizes) >= 2 and max(sizes) <= min(sizes) * 2 + 2:    # blocks of the same width
                    return True
                at = letters.find(wanted, at + 1)
    return False
