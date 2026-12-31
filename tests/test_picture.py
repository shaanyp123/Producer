import base64
import random
import struct
import zlib

from producer.picture import Thumbnail, biggest_change, read_png

# A real PNG as a browser writes it, 64 by 36: left half black, right half a grey ramp from dark to light.
REAL_PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAEAAAAAkCAIAAAC2bqvFAAABTElEQVR4AbyXXWrDYAwEi38OZt//UB1YEOJL+9Ba47CIjR6kHSWBePuSX9d13ffdK29R78TTRPG90kS9E08T6QDHcez7fp4nNb7X5/03AEi8bRs1Ckn88/4bACR+fmmAf5yjA7A1u6WqA1RuDAoPBo14HYCU+f5g0LjXAaYu/dscHYCrR5WAt/EYFN8rTdQ78TRRfFUdgE3R5+6Rvg7wmXu2owNw5tnEyzQdYNk3zqMDjCdeLqIDLPvGeXSA8cTLRXSAZd84jw4wnni5iA6w7Bvn0QF64vyT6534J30dIJ8AQdHz5y+GoD7nDwD/e/pnXxik+gZAMWBQSDDouX8DICmlqgNU7v5LHfQ6QH1PimS2owOQe/DeTAt/zdQBss+rOkDdTGLQAaTcdRcdoDZJJDqAlLvuogPUJolEB5By1110gNokkegAUu66yzcAAAD//9YVKEoAAAAGSURBVAMA6/5HiSMaEcsAAAAASUVORK5CYII=")


def make_png(width, height, pixels, style=0, channels=3):
    """A PNG written with one chosen row style, so every way a PNG can store a row is read back correctly."""
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    rows, previous = b"", bytes(width * channels)
    for y in range(height):
        row = bytes(pixels[y * width * channels:(y + 1) * width * channels])
        stored = bytearray()
        for i, value in enumerate(row):
            left = row[i - channels] if i >= channels else 0
            up = previous[i]
            corner = previous[i - channels] if i >= channels else 0
            guess = left + up - corner
            a, b, c = abs(guess - left), abs(guess - up), abs(guess - corner)
            closest = left if a <= b and a <= c else up if b <= c else corner
            stored.append((value - [0, left, up, (left + up) >> 1, closest][style]) & 255)
        rows += bytes([style]) + bytes(stored)
        previous = row
    colour = {1: 0, 2: 4, 3: 2, 4: 6}[channels]
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, colour, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def flat(width, height, shade):
    return Thumbnail(width, height, bytes([shade]) * (width * height))


def test_a_real_png_is_read_correctly():
    t = read_png(REAL_PNG)
    assert (t.width, t.height) == (64, 36)
    assert t.grey[0] == 0 and t.grey[31] == 0                    # the black half
    assert 60 < t.grey[32] < 70 and 185 < t.grey[35 * 64 + 40] < 195   # the ramp, dark at the top and light at the bottom


def test_every_way_a_png_stores_a_row_is_read_back_the_same():
    rng = random.Random(7)
    for channels in (1, 2, 3, 4):
        pixels = bytes(rng.randrange(256) for _ in range(20 * 12 * channels))
        expected = read_png(make_png(20, 12, pixels, 0, channels)).grey
        for style in (1, 2, 3, 4):
            assert read_png(make_png(20, 12, pixels, style, channels)).grey == expected
    grey = bytes(rng.randrange(256) for _ in range(20 * 12))
    assert read_png(make_png(20, 12, grey, 4, 1)).grey == grey         # grey in, the same grey out


def test_anything_that_is_not_a_small_png_is_refused_not_guessed():
    assert read_png(b"") is None and read_png(b"not a picture") is None
    assert read_png(REAL_PNG[:200]) is None                            # cut off part way
    assert read_png(make_png(600, 400, bytes(600 * 400 * 3))) is None  # far bigger than the small copy ever is


def test_grain_and_a_ticking_clock_are_the_same_picture_but_one_new_thing_is_not():
    rng = random.Random(3)
    base = bytes(rng.randrange(60, 200) for _ in range(64 * 36))
    still = Thumbnail(64, 36, base)
    grain = Thumbnail(64, 36, bytes(max(0, min(255, v + rng.randrange(-3, 4))) for v in base))
    assert biggest_change(still, grain) < 8                            # camera grain
    clock = bytearray(base)
    clock[5 * 64 + 5] = 255 - clock[5 * 64 + 5]                        # one pixel of a clock digit changing
    assert biggest_change(still, Thumbnail(64, 36, bytes(clock))) < 8
    corner = bytearray(base)
    for y in range(28, 34):
        for x in range(54, 62):
            corner[y * 64 + x] = 250                                   # something small appears in one corner
    assert biggest_change(still, Thumbnail(64, 36, bytes(corner))) > 8
    assert biggest_change(flat(64, 36, 0), flat(64, 36, 255)) == 255
    assert biggest_change(None, still) == 255 and biggest_change(still, flat(32, 18, 0)) == 255
