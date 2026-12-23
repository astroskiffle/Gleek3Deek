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


# ----- the Details view
def test_details_cells_and_widths():
    import gallery_details as gd
    e = {"dir": False, "ext": ".obj", "size": 2048, "mtime": 86400.0, "related": False, "kind": ""}
    t, size, when, stars, tags = gd.row_cells(e, {"rating": 3, "tags": ["a", "b"]})
    assert (t, size, stars, tags) == ("OBJ model", "2.0 KB", "★★★", "a, b") and when
    img = {"dir": False, "ext": ".png", "size": 5, "mtime": 1.0, "related": True, "kind": "image"}
    assert gd.row_cells(img, None)[0] == "PNG image"
    assert gd.row_cells({"dir": True, "name": "x"}, None)[0] == "Folder"
    assert gd.row_cells({"dir": False, "ext": ".mtl", "size": 1, "mtime": 1.0, "related": True, "kind": "text"}, None)[0] == "MTL text"
    assert gd.parse_widths("100,100,100,100,100,100") == [100] * 6
    assert gd.parse_widths("garbage") == gd.DEFAULT_WIDTHS and gd.parse_widths("1,2") == gd.DEFAULT_WIDTHS


@needs_qt
def test_details_view_shrinks_the_rating_font_so_five_stars_always_fit(app, tmp_path):
    """Regression test: at the row's normal font size, five stars didn't fit the Rating column's usual width and
    got elided to "★★★...", hiding exactly the rating a 5-star file most needs to show. The delegate now draws
    stars a size smaller so all five always fit; this checks that shrunk size actually fits the default column
    width, and that painting a row doesn't leave the painter's font changed for whatever is painted after it."""
    import library
    import gallery
    import gallery_details as gd
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QFontMetrics, QPainter, QPixmap
    from PySide6.QtWidgets import QStyleOptionViewItem

    folder = _folder(tmp_path)
    g = gallery.Gallery()
    g.set_library(library.Library(str(tmp_path / "gleek3deek-library.json")))
    g.populate(folder)
    g.set_view("details")
    g.resize(700, 400)
    path = os.path.join(folder, "a.obj")
    it = g._items[path]
    g.setCurrentItem(it)
    g.set_rating_selected(5)
    it = g._items[path]                                  # a rating rebuilds the rows
    assert it.data(gd.ROLE_COLS)[3] == "★★★★★"

    pm = QPixmap(gd.DEFAULT_WIDTHS[4] + 20, gd.ROW_H)
    painter = QPainter(pm)
    original_font = painter.font()
    option = QStyleOptionViewItem()
    option.rect = QRect(0, 0, pm.width(), pm.height())
    g._details_delegate.paint(painter, option, g.indexFromItem(it))
    assert painter.font().pointSizeF() == original_font.pointSizeF()      # not left shrunk for later cells/rows
    painter.end()

    # the same shrink the delegate applied must actually make five stars fit the Rating column as shipped
    shrunk = original_font
    base_pt = shrunk.pointSizeF() if shrunk.pointSizeF() > 0 else shrunk.pointSize()
    shrunk.setPointSizeF(max(6.0, base_pt * 0.7))
    w = gd.DEFAULT_WIDTHS[4] - 12
    assert QFontMetrics(shrunk).horizontalAdvance("★★★★★") <= w
    g.close()


@needs_qt
def test_details_view_switches_and_keeps_the_items(app, tmp_path):
    import gallery
    folder = _folder(tmp_path)
    g = gallery.Gallery()
    g.related = True
    g.populate(folder)
    n = g.count()
    paths = g.asset_paths()
    g.set_view("details")
    g.resize(700, 400)
    assert g.details and g.count() == n and g.asset_paths() == paths
    assert g.viewMode() == gallery.QListView.ListMode and g._header.isHidden() is False
    it = g._items[os.path.join(folder, "a.obj")]
    assert it.data(gallery.gallery_details.ROLE_COLS)[0] == "OBJ model"
    sizes = g._details_delegate.sizeHint(None, None)
    assert sizes.height() == gallery.gallery_details.ROW_H
    g.set_card_size(150)                                         # remembered, not applied while in Details
    assert g.iconSize().width() == gallery.gallery_details.ICON_PX
    g.set_view("grid")
    assert not g.details and g.viewMode() == gallery.QListView.IconMode and g.iconSize().width() == 150
    assert g._header.isHidden() and g.count() == n


@needs_qt
def test_details_header_click_asks_for_sorts(app):
    import gallery
    g = gallery.Gallery()
    asked = []
    g.sort_requested.connect(asked.append)
    h = g._header
    h.show_sort(0)
    h._clicked(0)                      # Name again: reverse
    h._clicked(2)                      # Size: largest first
    g.set_sort(4)
    h._clicked(2)                      # Size again: smallest first
    h._clicked(4)                      # Rating: not sortable
    assert asked == [1, 4, 5]


@needs_qt
def test_details_paints_a_row(app, tmp_path):
    from PySide6.QtGui import QImage, QPainter
    import gallery
    folder = _folder(tmp_path)
    g = gallery.Gallery()
    g.related = True
    g.populate(folder)
    g.set_view("details")
    g.resize(700, 300)
    g.show()
    app.processEvents()
    img = QImage(700, 300, QImage.Format_RGB32)
    g.render(img)
    assert img.width() == 700
    g.close()


@needs_qt
def test_wheel_moves_about_eighty_one_256ths_of_a_row_per_notch_in_thumbnails(app, tmp_path):
    import gallery
    g = gallery.Gallery()
    g.set_card_size(100)
    row = g.gridSize().height()
    assert g.verticalScrollMode() == gallery.QAbstractItemView.ScrollPerPixel
    assert abs(g.verticalScrollBar().singleStep() * 3 - row * 81 / 256) <= 3
    g.set_view("details")
    g.set_view("grid")                                           # back again: the step is set again, not left at a row's height
    assert abs(g.verticalScrollBar().singleStep() * 3 - row * 81 / 256) <= 3
    g.set_card_size(150)
    assert abs(g.verticalScrollBar().singleStep() * 3 - g.gridSize().height() * 81 / 256) <= 3
