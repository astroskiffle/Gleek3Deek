"""Turntable and contact-sheet maths: frame steps, the GIF writer (read back with an independent decoder), the ffmpeg
command and the sheet layout. No window or graphics card is involved."""
import struct

import numpy as np
import pytest

import turntable as T


# ----- a small independent GIF reader (spec: LZW with 9..12 bit codes) -----------------------------------------------
def _lzw_decode(data: bytes, min_size: int) -> bytes:
    clear, eoi = 1 << min_size, (1 << min_size) + 1
    size, nxt = min_size + 1, eoi + 1
    table = {i: bytes([i]) for i in range(clear)}
    out, acc, nacc, pos, prev = bytearray(), 0, 0, 0, None
    while True:
        while nacc < size:
            acc |= data[pos] << nacc
            nacc += 8
            pos += 1
        code = acc & ((1 << size) - 1)
        acc >>= size
        nacc -= size
        if code == clear:
            size, nxt, prev = min_size + 1, eoi + 1, None
            table = {i: bytes([i]) for i in range(clear)}
            continue
        if code == eoi:
            return bytes(out)
        if prev is None:
            entry = table[code]
        else:
            entry = table[code] if code in table else prev + prev[:1]
            table[nxt] = prev + entry[:1]
            nxt += 1
            if nxt == (1 << size) and size < 12:
                size += 1
        out += entry
        prev = entry


def _read_gif(data: bytes) -> dict:
    assert data[:6] == b"GIF89a" and data[-1:] == b"\x3b"
    w, h, flags = struct.unpack("<HHB", data[6:11])
    pos = 13
    assert flags & 0x80
    ncol = 2 << (flags & 7)
    pal = np.frombuffer(data[pos:pos + 3 * ncol], np.uint8).reshape(-1, 3)
    pos += 3 * ncol
    frames, delays, loop = [], [], None
    while data[pos] != 0x3B:
        if data[pos] == 0x21:
            label = data[pos + 1]
            if label == 0xF9:
                delays.append(struct.unpack("<H", data[pos + 4:pos + 6])[0])
            if label == 0xFF and data[pos + 3:pos + 14] == b"NETSCAPE2.0":
                loop = struct.unpack("<H", data[pos + 16:pos + 18])[0]
            pos += 2
            while data[pos]:
                pos += data[pos] + 1
            pos += 1
        else:
            assert data[pos] == 0x2C
            pos += 10
            mn = data[pos]
            pos += 1
            blob = bytearray()
            while data[pos]:
                blob += data[pos + 1:pos + 1 + data[pos]]
                pos += data[pos] + 1
            pos += 1
            frames.append(np.frombuffer(_lzw_decode(bytes(blob), mn), np.uint8).reshape(h, w))
    return {"size": (w, h), "pal": pal, "frames": frames, "delays": delays, "loop": loop}


def _picture(h, w, seed=0):
    y, x = np.mgrid[0:h, 0:w]
    base = np.stack([x * 255 // max(1, w - 1), y * 255 // max(1, h - 1), (x + y) * 127 // max(1, w + h)], axis=2)
    noise = np.random.default_rng(seed).integers(-5, 6, base.shape)
    return np.clip(base + noise, 0, 255).astype(np.uint8)


# ----- steps and sizes -----------------------------------------------------------------------------------------------
def test_frame_steps_make_a_seamless_loop():
    s = T.frame_steps(72)
    assert len(s) == 72 and s[0] == 0.0
    assert sum(s) == pytest.approx(355.0)                       # one step short of the full turn: the loop closes
    assert T.frame_steps(4, clockwise=False) == [0.0, -90.0, -90.0, -90.0]
    assert T.frame_steps(0) == [0.0]


def test_sizes_are_even_and_keep_the_shape():
    assert T.fit_long_side(1000, 600, 480) == (480, 288)
    w, h = T.fit_long_side(801, 601, 0)
    assert w % 2 == 0 and h % 2 == 0
    w, h = T.fit_long_side(500, 333, 721)
    assert max(w, h) in (721, 722) and w % 2 == 0 and h % 2 == 0
    assert T.wrap_degrees(190) == -170 and T.wrap_degrees(-190) == 170


# ----- GIF -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("n", [0, 1, 2, 300, 5000, 90000])
def test_lzw_round_trip(n):
    data = bytes(np.random.default_rng(n).integers(0, 256, n, dtype=np.uint8))
    enc = T.lzw_encode(data)
    assert _lzw_decode(enc, 8) == data


def test_lzw_round_trip_on_flat_and_repetitive_data():
    for data in (bytes(70000), bytes([i % 7 for i in range(70000)]), bytes([(i // 300) % 256 for i in range(100000)])):
        assert _lzw_decode(T.lzw_encode(data), 8) == data


def _plain_lzw(data: bytes, min_size: int = 8) -> bytes:
    """The straightforward encoder the quick one replaced: they must write the same bytes."""
    clear = 1 << min_size
    out, acc, nacc = bytearray(), 0, 0
    size, nxt, table = min_size + 1, clear + 2, {}

    def emit(code):
        nonlocal acc, nacc
        acc |= code << nacc
        nacc += size
        while nacc >= 8:
            out.append(acc & 255)
            acc >>= 8
            nacc -= 8

    emit(clear)
    prefix = -1
    for b in data:
        if prefix < 0:
            prefix = b
            continue
        c = table.get((prefix, b))
        if c is not None:
            prefix = c
            continue
        emit(prefix)
        if nxt < 4096:
            table[(prefix, b)] = nxt
            if nxt == (1 << size) and size < 12:
                size += 1
            nxt += 1
        else:
            emit(clear)
            table.clear()
            size, nxt = min_size + 1, clear + 2
        prefix = b
    if prefix >= 0:
        emit(prefix)
    emit(clear + 1)
    if nacc:
        out.append(acc & 255)
    return bytes(out)


def test_the_quick_lzw_writes_the_same_bytes_as_the_plain_one():
    rng = np.random.default_rng(7)
    cases = [b"", bytes([5]), bytes(200000), bytes(rng.integers(0, 256, 60000, dtype=np.uint8))]
    for i in range(150):
        d = rng.integers(0, int(rng.integers(1, 257)), int(rng.integers(1, 1500)), dtype=np.uint8)
        if i % 3:
            d = np.repeat(d, rng.integers(1, int(rng.integers(2, 300)), len(d)))[:60000]
        cases.append(d.tobytes())
    for data in cases:
        want = _plain_lzw(data)
        assert T.lzw_encode(data) == want
        if data:                                                 # both ways of walking the picture, whichever would have been picked
            for walk in (T._lzw_runs, T._lzw_bytes):
                assert walk(data, 256) == T._lzw_bytes(data, 256)


def test_every_colour_gets_the_nearest_palette_entry():
    pal, lut = T.make_palette([_picture(60, 80, 3)])
    keys = np.arange(0, 32768, 37)
    far = ((T._key_color(keys)[:, None, :] - pal[None].astype(np.int64)) ** 2).sum(axis=2)
    assert (lut[keys] == far.argmin(axis=1)).all()


def test_gif_progress_can_stop_the_work():
    seen = []

    class Stop(Exception):
        pass

    def progress(i, n):
        seen.append((i, n))
        if i == 2:
            raise Stop()

    with pytest.raises(Stop):
        T.encode_gif([_picture(20, 30)] * 5, progress=progress)
    assert seen == [(1, 5), (2, 5)]


def test_gif_has_the_right_structure():
    frames = [np.roll(_picture(40, 60), i * 7, axis=1) for i in range(5)]
    g = _read_gif(T.encode_gif(frames, fps=25))
    assert g["size"] == (60, 40) and len(g["frames"]) == 5 and g["loop"] == 0
    assert g["delays"] == [4] * 5                                # 25 fps = 4 hundredths of a second
    assert len(g["pal"]) == 256


def test_gif_pictures_are_close_to_the_originals():
    frames = [_picture(50, 70, 1), _picture(50, 70, 2)]
    g = _read_gif(T.encode_gif(frames))
    for src, idx in zip(frames, g["frames"]):
        back = g["pal"][idx]
        assert float(np.abs(back.astype(int) - src.astype(int)).mean()) < 8.0


def test_gif_checks_its_input():
    with pytest.raises(ValueError):
        T.encode_gif([])
    with pytest.raises(ValueError):
        T.encode_gif([np.zeros((4, 4, 3), np.uint8), np.zeros((5, 4, 3), np.uint8)])


def test_gif_delay_is_never_below_two():
    assert T.gif_delay(24) == 4 and T.gif_delay(100) == 2 and T.gif_delay(1) == 100


def test_few_colours_stay_exact():
    a = np.zeros((20, 20, 3), np.uint8)
    a[:, :10] = (200, 40, 40)
    a[:, 10:] = (40, 40, 200)
    g = _read_gif(T.encode_gif([a]))
    back = g["pal"][g["frames"][0]].astype(int)
    assert float(np.abs(back - a.astype(int)).max()) <= 8        # 5-bit colours: within a quantisation step


# ----- ffmpeg --------------------------------------------------------------------------------------------------------
def test_ffmpeg_command():
    cmd = T.ffmpeg_args("ffmpeg", "f/frame_%04d.png", 24, "out.mp4")
    assert cmd[0] == "ffmpeg" and "f/frame_%04d.png" in cmd and cmd[-1] == "out.mp4"
    assert "yuv420p" in cmd and "libx264" in cmd and cmd[cmd.index("-framerate") + 1] == "24"


def test_find_ffmpeg_honours_the_variable(tmp_path, monkeypatch):
    f = tmp_path / "ffmpeg.exe"
    f.write_text("x")
    monkeypatch.setenv("GLEEK_FFMPEG", str(f))
    assert T.find_ffmpeg() == str(f)


# ----- contact sheet -------------------------------------------------------------------------------------------------
def test_auto_cols_is_wider_than_tall():
    assert T.auto_cols(1) == 1 and T.auto_cols(12) == 4 and 1 <= T.auto_cols(200) <= 200
    assert T.auto_cols(200) > T.auto_cols(20)


def test_sheet_layout_geometry():
    lay = T.sheet_layout(5, 3, 100, 80, label_h=20, pad=10, margin=16, title_h=30)
    assert lay["cols"] == 3 and lay["rows"] == 2 and len(lay["cells"]) == 5
    W, H = lay["size"]
    assert W == 16 * 2 + 3 * 100 + 2 * 10 and H == 16 * 2 + 30 + 2 * 100 + 10
    for x, y in lay["cells"]:
        assert 16 <= x and x + 100 <= W - 16 and 16 + 30 <= y and y + 100 <= H - 16
    boxes = [(x, y, x + 100, y + 100) for x, y in lay["cells"]]
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]      # no two cells overlap


def test_sheet_layout_handles_few_and_none():
    assert T.sheet_layout(0, 0, 10, 10)["cells"] == []
    assert T.sheet_layout(2, 9, 10, 10)["cols"] == 2


def test_fit_in_centres_and_limits_enlargement():
    assert T.fit_in(100, 50, 200, 200) == (0, 50, 200, 100)
    x, y, w, h = T.fit_in(10, 10, 400, 400)
    assert w == 40 and h == 40 and x == 180 and y == 180        # never enlarged more than 4x


# ----- animation schedules ---------------------------------------------------------------------------------------------
def test_turn_steps_full_and_partial():
    assert T.turn_steps(4, 360) == T.frame_steps(4, 360)                  # a full turn stops a step short (loops)
    st = T.turn_steps(4, 90)
    assert st[0] == 0 and abs(sum(st) - 90) < 1e-9                         # a partial turn ends exactly at 90
    assert sum(T.turn_steps(4, 90, False)) == pytest.approx(-90)
    assert T.turn_steps(5, 0) == [0.0] * 5                                 # pure explode: the camera stays


@pytest.mark.parametrize("n,hold,pp", [(10, 0, False), (10, 2, False), (10, 1, True), (12, 3, True), (3, 5, True), (2, 0, False), (1, 0, False)])
def test_explode_factors_length_and_range(n, hold, pp):
    f = T.explode_factors(n, 0.0, 1.0, "smooth", hold, pp)
    assert len(f) == n and all(0.0 <= x <= 1.0 for x in f)


def test_explode_factors_shapes():
    f = T.explode_factors(10, 0.0, 1.0, "linear", 2, False)
    assert f[:3] == [0.0, 0.0, 0.0] and f[-3:] == [1.0, 1.0, 1.0] and f == sorted(f)
    g = T.explode_factors(12, 0.2, 0.8, "smooth", 0, True)                   # partial range, out and back
    assert g[0] == pytest.approx(0.2) and max(g) == pytest.approx(0.8) and g[-1] > 0.2 and g[-1] < 0.5
    e = T.explode_factors(9, 0, 1, "in")
    assert e[4] < 0.5 and T.explode_factors(9, 0, 1, "out")[4] > 0.5      # ease in starts slowly, ease out ends slowly
    assert T.explode_factors(5, 0.5, 0.5) == [0.5] * 5


def test_stagger_unit_factors():
    ranks = np.array([0.0, 0.5, 1.0])
    assert list(T.stagger_unit_factors(0.4, 0, 1, ranks, 0)) == [0.4, 0.4, 0.4]       # no stagger: all together
    start = T.stagger_unit_factors(0.0, 0, 1, ranks, 0.5)
    assert list(start) == [0.0, 0.0, 0.0]
    mid = T.stagger_unit_factors(0.5, 0, 1, ranks, 0.5)
    assert mid[0] > mid[1] > mid[2] == 0.0                                              # the first part is furthest along
    end = T.stagger_unit_factors(1.0, 0, 1, ranks, 0.5)
    assert np.allclose(end, 1.0)                                                          # all arrive together
    part = T.stagger_unit_factors(0.6, 0.2, 0.8, ranks, 0.4)                              # a partial range stays inside it
    assert (part >= 0.2 - 1e-9).all() and (part <= 0.8 + 1e-9).all()
    assert list(T.stagger_unit_factors(0.5, 0.5, 0.5, ranks, 0.5)) == [0.5, 0.5, 0.5]    # nothing to stagger


# ----- animated WebP, duration and time estimates --------------------------------------------------------------------------
def _webp(arr, **kw):
    import io
    PIL = pytest.importorskip("PIL.Image")
    b = io.BytesIO()
    PIL.fromarray(arr).save(b, "WEBP", **kw)
    return b.getvalue()


def test_webp_animation_roundtrip_opaque_and_alpha():
    import io
    Image = pytest.importorskip("PIL.Image")
    rng = np.random.default_rng(3)
    rgb = [rng.integers(0, 255, (20, 30, 3), dtype=np.uint8) for _ in range(4)]
    im = Image.open(io.BytesIO(T.encode_webp_anim([_webp(f, lossless=True) for f in rgb], (30, 20), 20)))
    assert im.size == (30, 20) and im.n_frames == 4
    for i in range(4):
        im.seek(i)
        assert np.array_equal(np.array(im.convert("RGB")), rgb[i])
    im.seek(1)
    im.load()                                                                 # newer Pillow only fills info["duration"] on load, not on seek()
    assert im.info["duration"] == 50                                         # 20 frames a second
    rgba = [np.dstack([f, np.full((20, 30), 128, np.uint8)]) for f in rgb]
    im = Image.open(io.BytesIO(T.encode_webp_anim([_webp(f, lossless=True) for f in rgba], (30, 20), 10)))
    im.seek(2)
    assert np.array(im.convert("RGBA"))[0, 0, 3] == 128                      # transparency survives
    lossy = Image.open(io.BytesIO(T.encode_webp_anim([_webp(rgb[0], quality=90)] * 2, (30, 20), 24)))
    assert lossy.n_frames == 2


def test_webp_anim_rejects_bad_input():
    with pytest.raises(ValueError):
        T.encode_webp_anim([], (10, 10))
    with pytest.raises(ValueError):
        T.encode_webp_anim([b"not a webp picture at all"], (10, 10))
    with pytest.raises(ValueError):
        T.webp_frame_chunks(b"RIFF\x04\x00\x00\x00WEBP")


def test_length_frames_and_estimates():
    assert T.frames_for(3, 24) == 72 and T.frames_for(100, 60) == 360 and T.frames_for(0.1, 5) == 8
    one = T.pt_frame_estimate(0.002, 128, 1280, 720)                          # rate is s per sample per megapixel
    assert one == pytest.approx(0.002 * 128 * 0.9216)
    assert T.pt_frame_estimate(0, 128, 100, 100) == 0
    assert T.blend_rate(0, 2.0) == 2.0 and T.blend_rate(2.0, 4.0) == 3.0 and T.blend_rate(2.0, 0) == 2.0
    assert [T.format_duration(x) for x in (4, 45, 600, 9000)] == ["4 s", "45 s", "10 min", "2 h 30 min"]


def test_crop_rect_is_the_biggest_centred_shape():
    import turntable as T
    assert T.crop_rect(1000, 500, None) == (0, 0, 1000, 500)
    assert T.crop_rect(1000, 500, (1, 1)) == (250, 0, 500, 500)
    x, y, w, h = T.crop_rect(1000, 500, (16, 9))
    assert (x, w, h) == (0, 1000, 562) or abs(w * 9 - h * 16) <= 16        # the full width is kept, the height trimmed
    x, y, w, h = T.crop_rect(400, 900, (9, 16))
    assert w == 400 and abs(h - 711) <= 1 and y == (900 - h) // 2
    for r in ((16, 9), (4, 5), (9, 16), (1, 1), (4, 3)):
        for size in ((1280, 720), (500, 900), (333, 777)):
            x, y, w, h = T.crop_rect(*size, r)
            assert 0 <= x and x + w <= size[0] and 0 <= y and y + h <= size[1] and abs(w / h - r[0] / r[1]) < 0.02


def test_aspect_keys():
    import turntable as T
    assert T.aspect_ratio("view") is None and T.aspect_ratio("9:16") == (9, 16) and T.aspect_ratio("nonsense") is None


def test_frame_size_cuts_to_the_shape_then_scales():
    assert T.frame_size(1600, 900, None, 800) == (800, 450)
    assert T.frame_size(1600, 900, (1, 1), 600) == (600, 600)             # the middle square of a wide viewport
    assert T.frame_size(900, 1600, (16, 9), 640) == (640, 360)
    assert T.frame_size(1601, 901, None, 0) == (1602, 902)                # as drawn, made even


def test_a_big_gif_is_warned_about_and_a_small_one_is_not():
    assert T.gif_size_note(640, 360, 48) == ""                            # about 11 MB of raw pictures
    note = T.gif_size_note(1920, 1080, 120)
    assert "1920 x 1080" in note and "120 frames" in note and "249 MB" in note and "WebP" in note
    assert T.gif_size_note(1024, 768, 60, limit_mb=40) != ""
    assert T.gif_size_note(1024, 768, 60, limit_mb=60) == ""              # 47 MB: under the default limit


def test_dim_rects_cover_exactly_what_the_frame_leaves_out():
    assert T.dim_rects(1600, 900, None) == []
    assert T.dim_rects(1600, 900, (16, 9)) == []                          # the shape fills the view: nothing to dim
    bands = T.dim_rects(1600, 900, (1, 1))                                # a square from the middle of a wide view
    assert bands == [(0, 0, 350, 900), (1250, 0, 350, 900)] or sorted(bands) == sorted([(0, 0, 350, 900), (1250, 0, 350, 900)])
    tall = T.dim_rects(900, 1600, (16, 9))
    assert sum(w * h for _x, _y, w, h in tall) + 900 * 506 == 900 * 1600  # the kept frame plus the bands is the whole view
    for x, y, w, h in T.dim_rects(1000, 700, (4, 5)):
        assert x >= 0 and y >= 0 and x + w <= 1000 and y + h <= 700 and w > 0 and h > 0
    area = sum(w * h for _x, _y, w, h in T.dim_rects(1000, 700, (4, 5)))
    _x, _y, cw, ch = T.crop_rect(1000, 700, (4, 5))
    assert area + cw * ch == 1000 * 700


def test_dim_frame_norm_is_the_kept_frame_as_fractions_from_the_bottom_left():
    assert T.dim_frame_norm(1600, 900, None) is None
    assert T.dim_frame_norm(1600, 900, (16, 9)) == (0.0, 0.0, 1.0, 1.0)
    x0, y0, x1, y1 = T.dim_frame_norm(1600, 900, (1, 1))
    assert (x0, y0, x1, y1) == (350 / 1600.0, 0.0, 1250 / 1600.0, 1.0)
    x0, y0, x1, y1 = T.dim_frame_norm(900, 1600, (16, 9))
    assert abs((x1 - x0) - 1.0) < 1e-9 and abs(y0 - (1600 - 506) / 2 / 1600.0) < 1e-9 and abs((y0 + y1) - 1.0) < 1e-9   # centred


def test_frame_widen_is_how_much_smaller_the_kept_frame_is_than_the_viewport():
    assert T.frame_widen(1600, 900, None) == 1.0
    assert T.frame_widen(1600, 900, (16, 9)) == 1.0                       # same shape: nothing to add
    assert T.frame_widen(1600, 900, (1, 1)) == 1.0                        # the square is as tall as the view and as wide as its short side
    assert abs(T.frame_widen(1600, 900, (9, 16)) - 506 / 900.0) < 1e-9    # a tall strip out of a wide view: 506 px wide of 900
    assert abs(T.frame_widen(900, 1600, (16, 9)) - 506 / 900.0) < 1e-9    # a wide strip out of a tall view
    assert T.frame_widen(1600, 900, (4, 5)) == T.frame_widen(1600, 900, (4, 5)) and 0 < T.frame_widen(1600, 900, (4, 5)) < 1
    assert T.frame_widen(0, 0, (1, 1)) == 1.0


def test_zoom_curve_is_the_models_size_scaled_between_its_smallest_and_largest():
    assert T.zoom_curve([]) == []
    assert T.zoom_curve([5.0, 5.0, 5.0]) == [0.0, 0.0, 0.0]                  # nothing grows: nothing to zoom
    z = T.zoom_curve([10, 12, 16, 18, 18, 18])
    assert z[0] == 0.0 and z[-1] == 1.0 and z == sorted(z)
    assert z[3] == z[4] == z[5] == 1.0                                       # it stops pulling back the moment the model stops growing
    out_back = T.zoom_curve([10, 14, 18, 14, 10])                            # out and back: the camera comes back with the model
    assert out_back == [0.0, 0.5, 1.0, 0.5, 0.0]


def test_plain_progress_is_the_overall_explode_amount_scaled():
    f = T.explode_factors(60, 0.0, 1.0, "linear", 0, False)
    assert all(abs(T.plain_progress(x, 0.0, 1.0) - x) < 1e-12 for x in f)    # all parts together: as it always was
    assert T.plain_progress(0.5, 0.5, 0.5) == 0.0                            # the explode does not change: nothing to zoom
    assert T.plain_progress(0.4, 0.2, 0.6) == pytest.approx(0.5)


@pytest.mark.parametrize("mode", ["smooth", "in", "out", "linear"])
def test_ease_inverse_undoes_ease(mode):
    for t in (0.0, 0.1, 0.25, 0.5, 0.77, 1.0):
        assert T.ease_inverse(T.ease(t, mode), mode) == pytest.approx(t, abs=1e-9)
    assert T.ease_inverse(-1, mode) == pytest.approx(0.0, abs=1e-12) and T.ease_inverse(2, mode) == pytest.approx(1.0, abs=1e-12)


def test_staggered_parts_arrive_gently_when_the_ease_is_not_linear():
    n, s = 90, 0.25
    ranks = [0.0, 0.5, 1.0]
    for mode in ("smooth", "out", "in"):
        f = T.explode_factors(n, 0.0, 1.0, mode, 0, False)
        amt = np.array([T.stagger_unit_factors(x, 0.0, 1.0, ranks, s, mode) for x in f])
        assert np.allclose(amt[0], 0.0) and np.allclose(amt[-1], 1.0)                       # all start home and finish apart
        assert (np.diff(amt, axis=0) >= -1e-12).all()                                       # and only ever move outward
    f = T.explode_factors(n, 0.0, 1.0, "smooth", 0, False)
    lin = np.array([T.stagger_unit_factors(x, 0.0, 1.0, ranks, s) for x in f])             # linear windows: cut off at full speed
    ez = np.array([T.stagger_unit_factors(x, 0.0, 1.0, ranks, s, "smooth") for x in f])    # each part eased
    def last_step(a):
        v = np.diff(a)
        done = int(np.argmax(a >= 1.0 - 1e-9))
        return v[done - 1] / v[:done].mean()
    assert last_step(lin[:, 0]) > 0.8                                                       # the first part stops almost at its average speed
    assert last_step(ez[:, 0]) < 0.15                                                       # eased: it slows right down as it arrives
    late = lambda a: np.diff(a)[int(np.argmax(a > 1e-9)) - 1] / np.diff(a).max()           # the last part's first step, against its fastest
    assert late(ez[:, 2]) < late(lin[:, 2])                                                 # and sets off gently
    same = [T.stagger_unit_factors(x, 0.0, 1.0, ranks, 0.0, "smooth") for x in f]          # no stagger: nothing changes
    assert all(np.allclose(r, x) for r, x in zip(same, f))


def test_shot_render_long_sizes_the_whole_viewport_so_the_cut_picture_gets_the_long_side():
    import turntable as T
    assert T.shot_render_long(1600, 900, None, 0) == 0
    assert T.shot_render_long(1600, 900, None, 1200) == 1200                      # the whole viewport: as asked
    assert T.shot_render_long(1600, 900, (1, 1), 1000) == 1778                    # a square of 900 px is cut from 1600: draw 1.78x as big
    assert T.shot_render_long(900, 1600, (16, 9), 1920) == 3413                 # a tall window cut to 16:9 keeps only 900 of its 1600
    assert 1 in T.SHOT_SAMPLES or T.SHOT_SAMPLES[0] == 0
