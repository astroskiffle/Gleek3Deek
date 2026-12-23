"""Turntable and contact-sheet export: the parts that need no window and no graphics card.

* the camera steps of a turntable, and picture sizes
* an animated GIF writer (palette, LZW) that needs nothing but numpy
* the ffmpeg command for an MP4 (used only when ffmpeg is installed)
* the grid layout of a contact sheet

The rendering itself (the viewer, the dialogs) is in media_export.py.
"""
from __future__ import annotations

import math
import os
import shutil
import struct

import numpy as np

GIF_MAX_FPS = 50                      # a GIF frame delay is in hundredths of a second, and browsers treat under 2 as 10


# ---------------------------------------------------------------------------
# Turntable steps and sizes
# ---------------------------------------------------------------------------
def frame_steps(frames: int, degrees: float = 360.0, clockwise: bool = True) -> list:
    """Camera azimuth step before each frame: 0 for the first picture, then degrees/frames each time, so a full turn
    ends one step short of the start and the loop is seamless."""
    frames = max(1, int(frames))
    step = degrees / frames * (1.0 if clockwise else -1.0)
    return [0.0] + [step] * (frames - 1)


def turn_steps(frames: int, degrees: float = 360.0, clockwise: bool = True) -> list:
    """Camera azimuth step before each frame. A full turn (360 or more) stops one step short of the start so a loop is
    seamless; a partial turn ends exactly at `degrees`. 0 degrees = the camera does not move."""
    frames = max(1, int(frames))
    sign = 1.0 if clockwise else -1.0
    if degrees <= 0 or frames == 1:
        return [0.0] * frames
    if degrees >= 360.0:
        return frame_steps(frames, 360.0, clockwise)
    return [0.0] + [degrees / (frames - 1) * sign] * (frames - 1)


EASES = (("smooth", "Ease in and out"), ("linear", "Even speed"), ("in", "Ease in (slow start)"), ("out", "Ease out (slow end)"))


def ease(t: float, mode: str = "smooth") -> float:
    t = min(1.0, max(0.0, float(t)))
    if mode == "in":
        return t * t
    if mode == "out":
        return 1.0 - (1.0 - t) ** 2
    if mode == "smooth":
        return t * t * (3.0 - 2.0 * t)
    return t


def ease_inverse(p: float, mode: str = "smooth") -> float:
    """The time (0..1) at which ease(t, mode) reaches p: the other way round."""
    p = min(1.0, max(0.0, float(p)))
    if mode == "in":
        return p ** 0.5
    if mode == "out":
        return 1.0 - (1.0 - p) ** 0.5
    if mode == "smooth":
        return 0.5 - float(np.sin(np.arcsin(1.0 - 2.0 * p) / 3.0))
    return p


def _ease_array(t, mode: str):
    t = np.clip(np.asarray(t, float), 0.0, 1.0)
    if mode == "in":
        return t * t
    if mode == "out":
        return 1.0 - (1.0 - t) ** 2
    if mode == "smooth":
        return t * t * (3.0 - 2.0 * t)
    return t


def explode_factors(frames: int, start: float, end: float, mode: str = "smooth", hold: int = 0,
                    pingpong: bool = False) -> list:
    """The explode amount (0..1) for each of `frames` pictures: from `start` to `end`, eased, with `hold` still frames at
    each end. With `pingpong` it goes out and comes back (without repeating the first picture, so a loop is seamless)."""
    n = max(1, int(frames))
    start, end = min(1.0, max(0.0, float(start))), min(1.0, max(0.0, float(end)))
    if n == 1:
        return [start]

    def ramp(m: int) -> list:
        return [end] if m <= 1 else [start + (end - start) * ease(i / (m - 1), mode) for i in range(m)]

    hold = max(0, min(int(hold), (n - 2) // 2))
    avail = n - 2 * hold
    if not pingpong:
        seq = [start] * hold + ramp(avail) + [end] * hold
    else:
        a = max(2, min(avail, (avail + 2) // 2))
        b = avail - a
        back = ramp(b + 2)[::-1][1:-1] if b > 0 else []
        seq = [start] * hold + ramp(a) + [end] * hold + back
    seq = seq[:n] + [seq[-1]] * (n - len(seq))
    return seq


def stagger_unit_factors(f: float, start: float, end: float, ranks, stagger: float, mode: str = "linear") -> np.ndarray:
    """The explode amount of each part when the animation as a whole is at `f` (between start and end) and the parts set off one
    after another: the part with rank 0 starts at once, the one with rank 1 starts `stagger` (0..0.9) of the way through, and
    each takes the rest of the time. stagger 0 = all together.
    `mode` is the ease the overall amount was made with. With 'smooth', 'in' or 'out' each part eases its own move with it, so a part
    arrives gently (and a late one sets off gently) instead of being cut off at full speed when its time is up; 'linear' keeps hard ends."""
    ranks = np.asarray(ranks, float)
    stagger = min(0.9, max(0.0, float(stagger)))
    if stagger <= 0 or abs(end - start) < 1e-9:
        return np.full(len(ranks), float(f))
    p = (float(f) - start) / (end - start)
    if mode in ("smooth", "in", "out"):
        q = ease_inverse(p, mode)                      # back to the plain timeline the overall amount was eased from
        local = _ease_array(np.clip((q - stagger * ranks) / (1.0 - stagger), 0.0, 1.0), mode)
    else:
        local = np.clip((p - stagger * ranks) / (1.0 - stagger), 0.0, 1.0)
    return start + (end - start) * local


def plain_progress(f: float, lo: float, hi: float) -> float:
    """How far (0..1) the explode as a whole has got between its smallest and largest amount: what a zoom-out follows when all the
    parts move together."""
    if hi - lo < 1e-9:
        return 0.0
    return min(1.0, max(0.0, (float(f) - lo) / (hi - lo)))


def zoom_curve(extents) -> list:
    """How far (0..1) a zoom-out has pulled back at each picture, given how wide the exploded model is in each one (its size at that
    moment, from the real positions of the parts). Pacing the camera by the model's real width means it stops pulling back the moment
    the model stops growing, whichever parts set off first or travel furthest: a camera that kept on after that made parts that had
    already arrived drift back toward the middle of the picture. Out and back (ping-pong) comes back with the model."""
    e = np.asarray(extents, float).reshape(-1)
    if len(e) == 0:
        return []
    lo, hi = float(e.min()), float(e.max())
    if hi - lo < 1e-9 * max(1.0, abs(hi)):
        return [0.0] * len(e)
    return [float(v) for v in np.clip((e - lo) / (hi - lo), 0.0, 1.0)]


def even(n: int) -> int:
    """MP4 (yuv420p) needs even picture sizes."""
    n = max(2, int(n))
    return n if n % 2 == 0 else n + 1


def fit_long_side(w: int, h: int, long_side: int, make_even: bool = True) -> tuple:
    """(w, h) scaled so the longer side is `long_side` (0 = keep the size)."""
    if long_side <= 0 or max(w, h) <= 0:
        out = (w, h)
    else:
        k = long_side / float(max(w, h))
        out = (max(1, int(round(w * k))), max(1, int(round(h * k))))
    return (even(out[0]), even(out[1])) if make_even else out


# ----- the shape of the pictures -------------------------------------------------------------------------------------
ASPECTS = (("view", "As the viewport is", None), ("16:9", "16:9 (wide screen)", (16, 9)), ("4:3", "4:3", (4, 3)),
           ("1:1", "1:1 (square)", (1, 1)), ("4:5", "4:5 (portrait post)", (4, 5)), ("9:16", "9:16 (tall, phone)", (9, 16)))


def aspect_ratio(key):
    """(w, h) for an ASPECTS key, or None for the viewport's own shape."""
    for k, _label, r in ASPECTS:
        if k == key:
            return r
    return None


def crop_rect(w: int, h: int, ratio) -> tuple:
    """(x, y, cw, ch): the biggest rectangle of shape `ratio` ((rw, rh), None = whole) centred in a w x h picture."""
    w, h = max(1, int(w)), max(1, int(h))
    if not ratio:
        return (0, 0, w, h)
    rw, rh = float(ratio[0]), float(ratio[1])
    if w * rh >= h * rw:                                  # the picture is wider than the shape: trim the sides
        ch, cw = h, max(1, int(round(h * rw / rh)))
    else:
        cw, ch = w, max(1, int(round(w * rh / rw)))
    cw, ch = min(cw, w), min(ch, h)
    return ((w - cw) // 2, (h - ch) // 2, cw, ch)


def frame_widen(vw: int, vh: int, ratio) -> float:
    """How much of the viewport's own framing the kept frame leaves room for, 1 or less. The camera's "frame the whole model" fits the
    model to the shorter side of the VIEWPORT; the pictures are cut to `ratio` afterwards, so when the kept frame's shorter side is
    smaller the model has to be fitted to that instead: pull the camera back by 1 / this number."""
    if not ratio or vw < 1 or vh < 1:
        return 1.0
    _x, _y, cw, ch = crop_rect(vw, vh, ratio)
    return max(0.05, min(1.0, min(cw, ch) / float(min(vw, vh))))


def dim_rects(w: int, h: int, ratio) -> list:
    """The four bands (x, y, w, h, top-left origin) outside the frame cut from a w x h view, for dimming what an export will leave out.
    Empty when there is no shape, or the shape fills the view."""
    if not ratio:
        return []
    x, y, cw, ch = crop_rect(w, h, ratio)
    w, h = max(1, int(w)), max(1, int(h))
    bands = ((0, 0, w, y), (0, y + ch, w, h - y - ch), (0, y, x, ch), (x + cw, y, w - x - cw, ch))
    return [b for b in bands if b[2] > 0 and b[3] > 0]


def dim_frame_norm(w: int, h: int, ratio):
    """The kept frame as (x0, y0, x1, y1) fractions of the view with the origin at the bottom left (how VTK counts), or None."""
    if not ratio or w < 1 or h < 1:
        return None
    x, y, cw, ch = crop_rect(w, h, ratio)
    return (x / float(w), (h - y - ch) / float(h), (x + cw) / float(w), (h - y) / float(h))


def frame_size(vw: int, vh: int, ratio, long_side: int) -> tuple:
    """(w, h) of the finished pictures: the middle of a vw x vh viewport cut to `ratio`, then scaled so the longer side is `long_side`
    (0 = as drawn), both sides even."""
    _x, _y, cw, ch = crop_rect(vw, vh, ratio)
    return fit_long_side(cw, ch, int(long_side), make_even=True)


SHOT_SAMPLES = (0, 64, 128, 256, 512, 1024)       # screenshot samples per pixel for a path-traced picture; 0 = automatic (256, 512 with glass)


def shot_render_long(vw: int, vh: int, ratio, long_side: int) -> int:
    """The long side to draw a whole viewport at so that, once it is cut to `ratio`, the picture's long side is `long_side`
    (0 stays 0: as drawn)."""
    if not long_side:
        return 0
    _x, _y, cw, ch = crop_rect(vw, vh, ratio)
    return max(16, int(round(float(long_side) * max(vw, vh) / max(cw, ch))))


GIF_WARN_MB = 60            # a GIF keeps every frame in full: past this much raw picture data it can get very large


def gif_size_note(w: int, h: int, frames: int, limit_mb: float = GIF_WARN_MB) -> str:
    """A warning for a GIF that is likely to be big, or '' when it is not. A GIF stores one byte per pixel per frame before
    compression, which is the most it can come to in practice; flat backgrounds compress it a lot, noisy ones hardly at all."""
    raw_mb = max(1, int(w)) * max(1, int(h)) * max(1, int(frames)) / 1.0e6
    if raw_mb < limit_mb:
        return ""
    return (f"A GIF of {int(w)} x {int(h)} with {int(frames)} frames can reach roughly {raw_mb:.0f} MB at worst (it keeps every frame in full). "
            "Animated WebP or MP4 are much smaller, or lower the size or the number of frames.")


def wrap_degrees(a: float) -> float:
    return (a + 180.0) % 360.0 - 180.0


# ---------------------------------------------------------------------------
# GIF
# ---------------------------------------------------------------------------
def _median_cut(colors: np.ndarray, counts: np.ndarray, n: int = 256) -> np.ndarray:
    """Palette (n x 3, uint8) from unique colours with their pixel counts, by weighted median cut."""
    boxes = [np.arange(len(colors))]
    while len(boxes) < n:
        best, best_score = -1, 0.0
        for i, b in enumerate(boxes):
            if len(b) < 2:
                continue
            c = colors[b].astype(np.int32)
            rng = int((c.max(axis=0) - c.min(axis=0)).max())
            score = rng * math.sqrt(float(counts[b].sum()))
            if score > best_score:
                best, best_score = i, score
        if best < 0:
            break
        b = boxes.pop(best)
        c = colors[b].astype(np.int32)
        axis = int(np.argmax(c.max(axis=0) - c.min(axis=0)))
        order = b[np.argsort(c[:, axis], kind="stable")]
        cum = np.cumsum(counts[order])
        cut = int(np.searchsorted(cum, cum[-1] / 2.0)) + 1
        cut = min(max(cut, 1), len(order) - 1)
        boxes += [order[:cut], order[cut:]]
    pal = np.zeros((n, 3), np.uint8)
    for i, b in enumerate(boxes):
        w = counts[b].astype(np.float64)
        pal[i] = np.clip((colors[b] * w[:, None]).sum(axis=0) / w.sum() + 0.5, 0, 255).astype(np.uint8)
    return pal


def _key5(rgb: np.ndarray) -> np.ndarray:
    """Pixel colours reduced to 5 bits per channel, as one integer 0..32767."""
    r = rgb[..., 0].astype(np.int32) >> 3
    g = rgb[..., 1].astype(np.int32) >> 3
    b = rgb[..., 2].astype(np.int32) >> 3
    return (r << 10) | (g << 5) | b


def _key_color(keys: np.ndarray) -> np.ndarray:
    r, g, b = (keys >> 10) & 31, (keys >> 5) & 31, keys & 31
    return np.stack([(r << 3) | (r >> 2), (g << 3) | (g >> 2), (b << 3) | (b >> 2)], axis=-1).astype(np.int32)


def make_palette(frames: list, max_samples: int = 400000) -> tuple:
    """A shared 256-colour palette for all frames, and a lookup from 5-bit colours to palette indexes."""
    parts = []
    per = max(1, max_samples // max(1, len(frames)))
    for f in frames:
        flat = f.reshape(-1, 3)
        step = max(1, len(flat) // per)
        parts.append(_key5(flat[::step]))
    counts = np.bincount(np.concatenate(parts), minlength=32768)
    keys = np.flatnonzero(counts)
    counts = counts[keys]
    colors = _key_color(keys).astype(np.float64)
    pal = _median_cut(colors, counts, 256)
    # nearest palette colour for each of the 32768 possible 5-bit colours
    # (the squared distance without the colour's own square, the same for every palette entry: whole numbers a float32 holds exactly)
    allc, palf = _key_color(np.arange(32768)).astype(np.float32), pal.astype(np.float32)
    lut = ((palf ** 2).sum(axis=1) - 2.0 * (allc @ palf.T)).argmin(axis=1).astype(np.uint8)
    return pal, lut


def _lzw_runs(data: bytes, clear: int) -> tuple:
    """(codes, positions of the clear codes) of the LZW stream, a run of equal bytes at a time: quick on flat colour and smooth gradients.
    Every prefix of a phrase in an LZW table is in the table too, so the longest known piece of a run is looked up, not walked to."""
    a = np.frombuffer(data, np.uint8)
    ends = np.append(np.flatnonzero(a[1:] != a[:-1]) + 1, len(a))
    values, lengths = a[ends - 1].tolist(), np.diff(ends, prepend=0).tolist()
    codes, marks, table, known = [clear], [], {}, {}         # known: value -> the codes of that value once, twice, three times...
    emit, get = codes.append, table.get
    first = nxt = clear + 2
    prefix = -1
    for b, left in zip(values, lengths):
        while left and prefix >= 0:                          # the phrase still open from the run before
            c = get((prefix << 8) | b)
            if c is not None:
                prefix = c
                left -= 1
                continue
            emit(prefix)
            if nxt < 4096:
                table[(prefix << 8) | b] = nxt
                nxt += 1
            else:
                marks.append(len(codes))
                emit(clear)
                table.clear()
                known.clear()
                nxt = first
            prefix = -1
        if not left:
            continue
        run = known.get(b)
        if run is None:
            run = known[b] = [b]
        while True:
            c = get((run[-1] << 8) | b)
            while c is not None:
                run.append(c)
                c = get((c << 8) | b)
            if left <= len(run):
                prefix = run[left - 1]
                break
            emit(run[-1])
            left -= len(run)
            if nxt < 4096:
                table[(run[-1] << 8) | b] = nxt
                run.append(nxt)
                nxt += 1
            else:
                marks.append(len(codes))
                emit(clear)
                table.clear()
                known.clear()
                nxt = first
                run = known[b] = [b]
    emit(prefix)
    return codes, marks


def _lzw_bytes(data: bytes, clear: int) -> tuple:
    """The same codes as _lzw_runs, a byte at a time: quicker on grainy pictures, where hardly two neighbours are equal."""
    codes, marks, table = [clear], [], {}
    emit, get = codes.append, table.get
    first = nxt = clear + 2
    prefix = data[0] << 8                                    # kept shifted, as are the codes in the table
    for b in data[1:]:
        c = get(prefix | b)
        if c is not None:
            prefix = c
            continue
        emit(prefix >> 8)
        if nxt < 4096:
            table[prefix | b] = nxt << 8
            nxt += 1
        else:
            marks.append(len(codes))
            emit(clear)
            table.clear()
            nxt = first
        prefix = b << 8
    emit(prefix >> 8)
    return codes, marks


def _pack_codes(codes: np.ndarray, bits: np.ndarray) -> bytes:
    """Codes of up to 12 bits each written one after another, lowest bit first."""
    end = np.cumsum(bits)
    start = end - bits
    size = (int(end[-1]) + 7) // 8
    out = np.zeros(size + 3, np.int64)
    first, spread = start >> 3, codes << (start & 7)
    for k in range(3):                                       # a code touches at most three bytes; no two codes share a bit, so adding is "or"
        out += np.bincount(first + k, (spread >> (8 * k)) & 255, minlength=size + 3).astype(np.int64)
    return out[:size].astype(np.uint8).tobytes()


def lzw_encode(data: bytes, min_size: int = 8) -> bytes:
    """GIF flavour of LZW (variable code size from min_size+1 up to 12 bits, clear and end codes)."""
    clear = 1 << min_size
    if not data:
        codes, marks = [clear], []
    else:
        a = np.frombuffer(data, np.uint8)
        grainy = np.count_nonzero(a[1:] != a[:-1]) > 0.3 * len(a)
        codes, marks = (_lzw_bytes if grainy else _lzw_runs)(data, clear)
    codes.append(clear + 1)
    codes = np.asarray(codes, np.int64)
    # the n-th code after a clear code is written when the table holds n-1 new entries, which is what its number of bits follows from
    pos, marks = np.arange(len(codes)), np.asarray([0] + marks, np.int64)
    entries = clear + 1 + pos - marks[np.maximum(np.searchsorted(marks, pos, side="left") - 1, 0)]
    bits = np.full(len(codes), min_size + 1, np.int64)
    for size in range(min_size + 1, 12):
        bits[entries > (1 << size)] = size + 1
    return _pack_codes(codes, bits)


def _blocks(data: bytes) -> bytes:
    out = bytearray()
    for i in range(0, len(data), 255):
        chunk = data[i:i + 255]
        out.append(len(chunk))
        out += chunk
    out.append(0)
    return bytes(out)


def gif_delay(fps: float) -> int:
    """Frame delay in hundredths of a second for this frame rate (never under 2)."""
    return max(2, int(round(100.0 / max(1.0, min(float(fps), GIF_MAX_FPS)))))


def encode_gif(frames: list, fps: float = 24.0, loop: int = 0, progress=None) -> bytes:
    """An animated GIF from RGB uint8 pictures of one size (H x W x 3). loop 0 = forever.
    progress(i, n) is called after each picture; an exception raised there (a Cancel button) stops the work."""
    if not frames:
        raise ValueError("no frames")
    h, w, _ = frames[0].shape
    if any(f.shape != (h, w, 3) for f in frames):
        raise ValueError("all frames must have the same size")
    pal, lut = make_palette(frames)
    out = bytearray(b"GIF89a")
    out += struct.pack("<HHBBB", w, h, 0xF7, 0, 0)              # global colour table of 256 colours
    out += pal.tobytes()
    out += b"\x21\xFF\x0BNETSCAPE2.0\x03\x01" + struct.pack("<H", loop) + b"\x00"
    delay = gif_delay(fps)
    for i, f in enumerate(frames):
        idx = lut[_key5(f)].astype(np.uint8)
        out += b"\x21\xF9\x04\x04" + struct.pack("<H", delay) + b"\x00\x00"     # disposal: leave in place
        out += b"\x2C" + struct.pack("<HHHHB", 0, 0, w, h, 0)
        out += b"\x08" + _blocks(lzw_encode(idx.tobytes(), 8))
        if progress:
            progress(i + 1, len(frames))
    out += b"\x3B"
    return bytes(out)


# ---------------------------------------------------------------------------
# MP4 through ffmpeg (only when it is installed)
# ---------------------------------------------------------------------------
def find_ffmpeg() -> str:
    """Path of ffmpeg: the GLEEK_FFMPEG variable, else the PATH, else ''."""
    env = os.environ.get("GLEEK_FFMPEG", "")
    if env and os.path.isfile(env):
        return env
    return shutil.which("ffmpeg") or ""


def ffmpeg_args(ffmpeg: str, pattern: str, fps: float, out_path: str, crf: int = 18) -> list:
    """Command line that turns numbered PNG pictures (pattern like 'frame_%04d.png') into an H.264 MP4."""
    return [ffmpeg, "-y", "-loglevel", "error", "-framerate", f"{float(fps):g}", "-i", pattern,
            "-c:v", "libx264", "-preset", "medium", "-crf", str(int(crf)), "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", out_path]


# ---------------------------------------------------------------------------
# Animated WebP (assembled from still WebP pictures, so it needs no encoder beyond Qt's own)
# ---------------------------------------------------------------------------
def _riff_chunk(tag: bytes, payload: bytes) -> bytes:
    return tag + struct.pack("<I", len(payload)) + payload + (b"\x00" if len(payload) & 1 else b"")


def webp_frame_chunks(data: bytes) -> tuple:
    """(image chunks, has_alpha) of a still WebP file: what an animation frame carries (ALPH + VP8, or VP8L)."""
    if len(data) < 20 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError("not a WebP picture")
    pos, out, alpha = 12, [], False
    while pos + 8 <= len(data):
        tag, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + size]
        if tag == b"VP8X":
            alpha = bool(body[0] & 0x10)
        elif tag in (b"ALPH", b"VP8 ", b"VP8L"):
            out.append(_riff_chunk(tag, body))
            alpha = alpha or tag == b"ALPH" or (tag == b"VP8L" and len(body) > 4 and bool((body[4] >> 4) & 1))
        pos += 8 + size + (size & 1)
    if not out:
        raise ValueError("no picture data in the WebP file")
    return b"".join(out), alpha


def encode_webp_anim(stills: list, size: tuple, fps: float = 24.0, loop: int = 0) -> bytes:
    """An animated WebP from still WebP pictures (bytes) that are all `size` = (width, height). loop 0 = forever."""
    if not stills:
        raise ValueError("no frames")
    w, h = int(size[0]), int(size[1])
    if not (0 < w <= 16384 and 0 < h <= 16384):
        raise ValueError("bad size")
    parts, any_alpha = [], False
    dur = max(1, min(0xFFFFFF, int(round(1000.0 / max(0.1, float(fps))))))
    for st in stills:
        chunks, alpha = webp_frame_chunks(st)
        any_alpha = any_alpha or alpha
        parts.append((chunks, alpha))
    body = bytearray(b"WEBP")
    flags = 0x02 | (0x10 if any_alpha else 0)
    body += _riff_chunk(b"VP8X", bytes([flags, 0, 0, 0]) + (w - 1).to_bytes(3, "little") + (h - 1).to_bytes(3, "little"))
    body += _riff_chunk(b"ANIM", b"\x00\x00\x00\x00" + struct.pack("<H", int(loop)))
    for chunks, alpha in parts:
        # clear pixels must not pile up from picture to picture: with alpha, wipe the frame first (dispose to background)
        fl = 0x01 if any_alpha else 0x02                      # bit0 dispose to background; bit1 do not blend
        hdr = (0).to_bytes(3, "little") * 2 + (w - 1).to_bytes(3, "little") + (h - 1).to_bytes(3, "little") + \
            dur.to_bytes(3, "little") + bytes([fl])
        body += _riff_chunk(b"ANMF", hdr + chunks)
    return b"RIFF" + struct.pack("<I", len(body)) + bytes(body)


# ---------------------------------------------------------------------------
# Duration and time estimates
# ---------------------------------------------------------------------------
def frames_for(seconds: float, fps: float, lo: int = 8, hi: int = 360) -> int:
    """How many pictures an animation of `seconds` at `fps` needs, kept within the dialog's limits."""
    return max(lo, min(hi, int(round(float(seconds) * float(fps)))))


def pt_frame_estimate(rate: float, spp: int, width: int, height: int) -> float:
    """Seconds for one path-traced picture, from `rate` = seconds per sample per megapixel measured on this computer."""
    return max(0.0, rate) * max(1, int(spp)) * max(1, width) * max(1, height) / 1.0e6


def blend_rate(old: float, new: float, weight: float = 0.5) -> float:
    """The remembered rate moved toward a new measurement (the first measurement is taken as it is)."""
    if new <= 0:
        return old
    return new if old <= 0 else old * (1.0 - weight) + new * weight


def format_duration(sec: float) -> str:
    sec = max(0.0, float(sec))
    if sec < 90:
        return f"{int(round(sec))} s"
    m = int(round(sec / 60.0))
    if m < 90:
        return f"{m} min"
    return f"{m // 60} h {m % 60:02d} min"


# ---------------------------------------------------------------------------
# Contact sheet layout
# ---------------------------------------------------------------------------
def auto_cols(n: int, aspect: float = 1.5) -> int:
    """Number of columns that makes the sheet roughly `aspect` times wider than tall."""
    n = max(1, int(n))
    return max(1, min(n, int(round(math.sqrt(n * aspect)))))


def sheet_layout(n: int, cols: int, cell_w: int, cell_h: int, label_h: int = 0, pad: int = 12, margin: int = 16,
                 title_h: int = 0) -> dict:
    """Where each cell goes: {'size': (W, H), 'cells': [(x, y), ...], 'rows': r, 'cols': c}."""
    n = max(0, int(n))
    cols = max(1, min(int(cols) if cols else auto_cols(n), max(1, n)))
    rows = max(1, int(math.ceil(n / cols))) if n else 1
    row_h = cell_h + label_h
    cells = [(margin + (i % cols) * (cell_w + pad), margin + title_h + (i // cols) * (row_h + pad)) for i in range(n)]
    W = margin * 2 + cols * cell_w + (cols - 1) * pad
    H = margin * 2 + title_h + rows * row_h + (rows - 1) * pad
    return {"size": (W, H), "cells": cells, "rows": rows, "cols": cols}


def fit_in(w: int, h: int, box_w: int, box_h: int) -> tuple:
    """(x, y, w, h) of a w x h picture scaled to fit a box and centred in it (never enlarged more than 4x)."""
    if w <= 0 or h <= 0:
        return (0, 0, box_w, box_h)
    k = min(box_w / float(w), box_h / float(h), 4.0)
    nw, nh = max(1, int(round(w * k))), max(1, int(round(h * k)))
    return ((box_w - nw) // 2, (box_h - nh) // 2, nw, nh)
