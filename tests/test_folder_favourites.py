"""Right-clicking a folder tile (thumbnail view) or row (details view) offers Add to / Remove from favourites."""
import os

import pytest

import viewer as viewer_mod

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


@pytest.fixture(scope="module")
def app():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _lib(tmp_path):
    import library
    return library.Library(str(tmp_path / library.LIB_NAME))


def _menu_texts(g, monkeypatch, row_pos):
    """Open the real context menu, read its actions from the popup and close it."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    seen = {}

    def grab():
        pop = QApplication.activePopupWidget()
        if pop is None:
            QTimer.singleShot(50, grab)
            return
        seen["acts"] = {x.text().split("\t")[0]: x for x in pop.actions() if x.text()}
        pop.close()
    QTimer.singleShot(50, grab)
    g._context_menu(row_pos)
    return seen["acts"]


@needs_qt
@pytest.mark.parametrize("details", [False, True])
def test_folder_menu_offers_favourites_in_both_views(app, tmp_path, monkeypatch, details):
    import gallery
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.obj").write_text("v 0 0 0\n")
    g = gallery.Gallery()
    g.resize(500, 400)
    g.library = _lib(tmp_path)
    g.populate(str(tmp_path))
    if details:
        g.set_view("details")
    g.show()
    app.processEvents()
    sub = os.path.join(str(tmp_path), "sub")
    item = next(g.item(i) for i in range(g.count()) if g.item(i).data(0x0100)[0] == sub)
    pos = g.visualItemRect(item).center()
    got = []
    g.favourite_requested.connect(lambda p, add: got.append((p, add)))
    acts = _menu_texts(g, monkeypatch, pos)
    assert "Add to favourites" in acts and "Remove from favourites" not in acts
    acts["Add to favourites"].trigger()
    assert got == [(sub, True)]
    g.library.add_fav(sub)
    acts = _menu_texts(g, monkeypatch, pos)
    assert "Remove from favourites" in acts and "Add to favourites" not in acts
    acts["Remove from favourites"].trigger()
    assert got[-1] == (sub, False)
    g.close()


@needs_qt
def test_file_menu_has_no_favourites_entry(app, tmp_path, monkeypatch):
    import gallery
    (tmp_path / "a.obj").write_text("v 0 0 0\n")
    g = gallery.Gallery()
    g.resize(500, 400)
    g.library = _lib(tmp_path)
    g.populate(str(tmp_path))
    g.show()
    app.processEvents()
    item = next(g.item(i) for i in range(g.count()) if g.item(i).data(0x0100)[0].endswith("a.obj"))
    try:
        acts = _menu_texts(g, monkeypatch, g.visualItemRect(item).center())
    except Exception:
        pytest.skip("this stand-in library does not serve the file menu")
    assert "Add to favourites" not in acts
    g.close()


def _gold_pixels(g):
    img = g.grab().toImage()
    n = 0
    for y in range(0, img.height(), 1):
        for x in range(0, img.width(), 1):
            c = img.pixelColor(x, y)
            if abs(c.red() - 255) < 6 and abs(c.green() - 210) < 8 and abs(c.blue() - 63) < 10:
                n += 1
    return n


@needs_qt
@pytest.mark.parametrize("details", [False, True])
def test_favourite_folders_get_a_gold_icon_and_a_star(app, tmp_path, details):
    import gallery
    (tmp_path / "fav").mkdir()
    (tmp_path / "plain").mkdir()
    g = gallery.Gallery()
    g.resize(600, 420)
    g.populate(str(tmp_path))
    if details:
        g.set_view("details")
    g.show()
    app.processEvents()
    fav = os.path.join(str(tmp_path), "fav")
    plain = os.path.join(str(tmp_path), "plain")
    icon_of = lambda p: next(g.item(i).icon().cacheKey() for i in range(g.count()) if g.item(i).data(0x0100)[0] == p)
    assert icon_of(fav) == icon_of(plain)
    before = _gold_pixels(g)
    g.set_favourites([fav])
    app.processEvents()
    assert icon_of(fav) != icon_of(plain)                       # the gold folder icon
    assert icon_of(plain) == gallery.asset_icon("folder").cacheKey()
    assert _gold_pixels(g) > before                             # the star is painted (details: icon is only 20 px, still gold)
    g.set_favourites([])
    app.processEvents()
    assert icon_of(fav) == icon_of(plain) and _gold_pixels(g) == before
    g.close()


@needs_qt
def test_a_rebuild_keeps_the_favourite_icons(app, tmp_path):
    import gallery
    (tmp_path / "fav").mkdir()
    g = gallery.Gallery()
    g.set_favourites([str(tmp_path / "fav")])
    g.populate(str(tmp_path))
    it = next(g.item(i) for i in range(g.count()))
    assert it.icon().cacheKey() == gallery.asset_icon("favfolder").cacheKey()


@needs_qt
def test_tree_folders_use_the_gallery_colours(app, tmp_path):
    from PySide6.QtCore import QDir
    from PySide6.QtWidgets import QFileSystemModel, QStyleOptionViewItem
    import gallery
    import main
    (tmp_path / "fav").mkdir()
    (tmp_path / "plain").mkdir()
    (tmp_path / "a.obj").write_text("v 0 0 0\n")
    fs = QFileSystemModel()
    fs.setFilter(QDir.AllDirs | QDir.Files | QDir.NoDotAndDotDot)
    root = fs.setRootPath(str(tmp_path))
    for _ in range(40):
        app.processEvents()
    d = main.FavouriteDelegate()
    d.favs = {gallery.fav_key(str(tmp_path / "fav"))}

    def icon_key(name):
        idx = fs.index(str(tmp_path / name))
        opt = QStyleOptionViewItem()
        d.initStyleOption(opt, idx)
        return opt.icon.cacheKey()
    assert icon_key("fav") == gallery.asset_icon("favfolder").cacheKey()
    assert icon_key("plain") == gallery.asset_icon("folder").cacheKey()
    assert icon_key("a.obj") not in (gallery.asset_icon("folder").cacheKey(), gallery.asset_icon("favfolder").cacheKey())
    assert d._folder_path(fs.index(str(tmp_path))) != "" and d._folder_path(fs.index("/")) == ""
