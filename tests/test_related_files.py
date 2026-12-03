"""Related files (pictures, .mtl, .json, .bin) in the gallery, and the preview pane. The gallery and pane need the
real Qt, so those tests are skipped when Qt is replaced by stand-ins; the file-type rules always run."""
import os

import pytest

import filetypes
import viewer as viewer_mod

real_qt = viewer_mod._QtBase is not object
needs_qt = pytest.mark.skipif(not real_qt, reason="needs the real Qt")


def test_kinds():
    assert filetypes.related_kind("a/b/tex.PNG") == "image"
    assert filetypes.related_kind("x.gif") == "image"
    assert filetypes.related_kind("m.mtl") == "text"
    assert filetypes.related_kind("scene.json") == "text"
    assert filetypes.related_kind("buf.bin") == "data"
    assert filetypes.related_kind(".png") == "image"
    for bad in ("clip.mp4", "song.mid", "sheet.xlsx", "setup.exe", "model.obj", "noext"):
        assert filetypes.related_kind(bad) == ""
    assert not filetypes.is_related("turntable.mp4")


def test_text_preview_is_cut_and_never_raises(tmp_path):
    p = tmp_path / "big.json"
    p.write_bytes(b"x" * 1000)
    body, cut = filetypes.read_text_preview(str(p), limit=100)
    assert len(body) == 100 and cut
    body, cut = filetypes.read_text_preview(str(p))
    assert not cut
    body, cut = filetypes.read_text_preview(str(tmp_path / "missing.json"))
    assert "could not" in body and not cut
    q = tmp_path / "bad.mtl"
    q.write_bytes(b"\xff\xfe newmtl a")
    assert "newmtl" in filetypes.read_text_preview(str(q))[0]


def _folder(tmp_path):
    (tmp_path / "a.obj").write_text("v 0 0 0\n")
    (tmp_path / "a.mtl").write_text("newmtl m\n")
    (tmp_path / "tex.png").write_bytes(b"\x89PNG not really")
    (tmp_path / "buf.bin").write_bytes(b"\0" * 8)
    (tmp_path / "notes.json").write_text("{}")
    (tmp_path / "turntable.mp4").write_bytes(b"x")
    (tmp_path / "song.mp3").write_bytes(b"x")
    (tmp_path / "sub").mkdir()
    return str(tmp_path)


def test_scan_folder_models_only_or_with_related(tmp_path):
    import gallery
    folder = _folder(tmp_path)
    names = lambda es: sorted(e["name"] for e in es if not e["dir"])
    assert names(gallery.scan_folder(folder)) == ["a.obj"]
    got = gallery.scan_folder(folder, related=True)
    assert names(got) == ["a.mtl", "a.obj", "buf.bin", "notes.json", "tex.png"]     # no .mp4, no .mp3
    flags = {e["name"]: e["related"] for e in got if not e["dir"]}
    assert flags["a.obj"] is False and flags["tex.png"] is True and flags["a.mtl"] is True
    assert any(e["dir"] and e["name"] == "sub" for e in got)


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@needs_qt
def test_gallery_keeps_model_lists_models_only(app, tmp_path):
    import gallery
    folder = _folder(tmp_path)
    g = gallery.Gallery()
    seen = []
    g.counts.connect(lambda s, t: seen.append((s, t)))
    need = g.populate(folder)
    assert [os.path.basename(p) for p in need] == ["a.obj"]
    assert g.count() == 2                                       # the folder tile and the model
    need = g.set_related(True)
    assert need == [] or [os.path.basename(p) for p in need] == ["a.obj"]
    assert g.count() == 6                                       # + .mtl .bin .json .png
    assert [os.path.basename(p) for p in g.asset_paths()] == ["a.obj"]
    assert [os.path.basename(p) for p in g.file_paths()] == ["a.obj"]
    assert seen[-1] == (1, 1)
    assert g._is_related(os.path.join(folder, "tex.png"))
    assert not g._is_related(os.path.join(folder, "a.obj"))
    g.set_related(False)
    assert g.count() == 2


@needs_qt
def test_related_item_opens_with_open_related_not_the_viewer(app, tmp_path):
    import gallery
    folder = _folder(tmp_path)
    g = gallery.Gallery()
    g.related = True
    g.populate(folder)
    opened, models = [], []
    g.open_related.connect(opened.append)
    g.open_asset.connect(models.append)
    g._activated(g._items[os.path.join(folder, "a.mtl")])
    g._activated(g._items[os.path.join(folder, "a.obj")])
    assert [os.path.basename(p) for p in opened] == ["a.mtl"]
    assert [os.path.basename(p) for p in models] == ["a.obj"]


@needs_qt
def test_image_thumbnail_is_made_in_the_background(app, tmp_path):
    from PySide6.QtGui import QImage, QColor
    import gallery
    img = QImage(300, 200, QImage.Format_RGB32)
    img.fill(QColor("red"))
    png = tmp_path / "pic.png"
    assert img.save(str(png))
    g = gallery.Gallery()
    g.related = True
    g.populate(str(tmp_path))
    g._img_pool.waitForDone(5000)
    app.processEvents()
    pm = g._thumbs.get(str(png))
    assert pm is not None and not pm.isNull()
    assert max(pm.width(), pm.height()) <= g.iconSize().width() * 2 + 40
    assert pm.width() == pm.height()                              # a square canvas: every picture card is the same size
    fr = pm.toImage()
    mid = fr.width() // 2
    row = [x for x in range(fr.width()) if fr.pixelColor(x, fr.height() // 2).alpha() > 0]
    assert 0.6 * fr.width() < (row[-1] - row[0] + 1) <= 0.8 * fr.width()    # the framed picture fills about 75 %
    assert fr.pixelColor(mid, fr.height() // 2).red() > 200 and fr.pixelColor(mid, fr.height() // 2).green() < 80


@needs_qt
def test_polaroid_frame_and_label(app):
    from PySide6.QtGui import QImage, QColor
    import gallery
    img = QImage(100, 60, QImage.Format_RGB32)
    img.fill(QColor("blue"))
    framed = gallery.polaroid(img, ".png")
    assert framed.width() > 100 and framed.height() > 60 + 2 * (framed.width() - 100) // 2
    bottom = framed.height() - (framed.width() - 100) // 2 - 1
    assert framed.pixelColor(framed.width() // 2, 1).red() > 200            # paper edge
    dark = sum(1 for x in range(framed.width() - 60, framed.width() - 4)
               for y in range(framed.height() - 14, framed.height() - 2) if framed.pixelColor(x, y).red() < 140)
    assert dark > 5                                                           # the PNG label sits in the lower strip
    assert gallery.polaroid(QImage(), ".png").isNull()


@needs_qt
def test_preview_pane_shows_each_kind(app, tmp_path):
    from PySide6.QtGui import QImage, QColor, QPixmap
    from preview import PreviewPane
    pv = PreviewPane()
    pv.resize(300, 400)
    pv.show_path("")
    assert pv.stack.currentWidget() is pv.note
    img = QImage(40, 30, QImage.Format_RGB32)
    img.fill(QColor("blue"))
    png = tmp_path / "p.png"
    img.save(str(png))
    pv.show_path(str(png))
    assert pv.stack.currentWidget() is pv.picture and "40 × 30" in pv.facts.text()
    m = tmp_path / "m.mtl"
    m.write_text("newmtl steel\nKd 1 1 1\n")
    pv.show_path(str(m))
    assert pv.stack.currentWidget() is pv.text and "newmtl steel" in pv.text.toPlainText()
    b = tmp_path / "b.bin"
    b.write_bytes(b"\0" * 5)
    pv.show_path(str(b))
    assert pv.stack.currentWidget() is pv.note and "5 bytes" in pv.note.text()
    o = tmp_path / "o.obj"
    o.write_text("v 0 0 0\n")
    pv.show_path(str(o))
    assert pv.stack.currentWidget() is pv.note                 # no thumbnail yet
    pv.show_path(str(o), QPixmap(img))
    assert pv.stack.currentWidget() is pv.picture
    bad = tmp_path / "broken.png"
    bad.write_bytes(b"not a png")
    pv.show_path(str(bad))
    assert pv.stack.currentWidget() is pv.note
    pv.show_path(str(tmp_path / "gone.png"))
    assert "gone" in pv.note.text()


@needs_qt
def test_small_in_square(app):
    from PySide6.QtGui import QImage, QColor
    import gallery
    img = QImage(60, 30, QImage.Format_RGB32)
    img.fill(QColor("green"))
    sq = gallery.small_in_square(img, 0.75)
    assert sq.width() == sq.height() == 80
    assert sq.pixelColor(40, 40).green() > 100 and sq.pixelColor(2, 2).alpha() == 0
    assert gallery.small_in_square(QImage()).isNull()


@needs_qt
def test_file_icons_fill_the_card_so_labels_line_up(app):
    from PySide6.QtCore import QSize
    import gallery
    for ext in (".mtl", ".json", ".bin", ".obj", "folder"):
        assert gallery.asset_icon(ext).actualSize(QSize(192, 192)) == QSize(192, 192), ext
