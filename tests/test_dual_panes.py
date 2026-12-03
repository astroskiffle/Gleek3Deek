"""Leaving two-pane mode keeps the LEFT pane's folder, also after the panes were swapped."""
import pytest

try:
    import main
    main.MainWindow._keep_left_pane
except Exception:                      # the stand-in Qt of the light test run cannot import the main window
    pytest.skip("needs the real Qt", allow_module_level=True)


class _Split:
    def __init__(self, order):
        self.order = order

    def indexOf(self, w):
        return self.order.index(w)


class _Win:
    _keep_left_pane = main.MainWindow._keep_left_pane

    @property
    def gallery(self):
        return self._galleries[self._active]


def _win(panes, galleries, order):
    w = _Win()
    w._panes, w._galleries, w.pane_split = list(panes), list(galleries), _Split(order)
    return w


def test_not_swapped_keeps_first():
    w = _win(["pA", "pB"], ["gA", "gB"], ["pA", "pB"])
    w._keep_left_pane()
    assert (w._panes, w._galleries) == (["pA", "pB"], ["gA", "gB"])


def test_swapped_keeps_the_left_one_which_is_second():
    w = _win(["pA", "pB"], ["gA", "gB"], ["pB", "pA"])         # pB is on the left now
    w._keep_left_pane()
    assert (w._panes, w._galleries) == (["pB", "pA"], ["gB", "gA"])    # index 0 = the left pane, which stays
    w._keep_left_pane()                                                  # stable when repeated
    assert w._galleries == ["gB", "gA"]


def test_single_pane_is_untouched():
    w = _win(["pA"], ["gA"], ["pA"])
    w._keep_left_pane()
    assert w._galleries == ["gA"]


class _Pane:
    def __init__(self, name):
        self.name, self.visible, self.title = name, True, None

    def setVisible(self, v):
        self.visible = v

    def show_title(self, on, text):
        self.title = (on, text)


class _G:
    def __init__(self, folder):
        self.folder, self.dual, self.virtual = folder, True, ""


class _Btn:
    def __init__(self):
        self.on = False

    def isChecked(self):
        return self.on

    def setChecked(self, v):
        self.on = v

    def blockSignals(self, _):
        pass


class _Settings:
    def setValue(self, *_a):
        pass


def test_turning_two_pane_off_after_a_swap_hides_the_RIGHT_pane_and_keeps_its_gallery_in_step():
    """The pane that stays visible has to be the left one; hiding must happen after the lists are reordered."""
    pa, pb = _Pane("A"), _Pane("B")
    ga, gb = _G("/a"), _G("/b")
    w = _win([pa, pb], [ga, gb], [pb, pa])                      # swapped: B (folder /b) is on the left
    w._set_dual = main.MainWindow._set_dual.__get__(w)
    w._pane_title_text = lambda g: g.folder
    w._sync_chrome = lambda: None
    w._active = 1
    w.settings, w.dual_btn, w.size_slider, w.sort_box = _Settings(), _Btn(), None, None
    w._set_dual(False)
    assert pb.visible and not pa.visible                         # B stays, A (right) is hidden
    assert w.gallery is gb and w._galleries == [gb, ga]
