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
