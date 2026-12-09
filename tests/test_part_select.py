"""Choosing parts for a render by number, range or name (pure logic: no viewer needed)."""
import pytest

import part_select as P

PARTS = [("Watch Face", ("Watch Face",)), ("Hand Setting", ("Hands", "Hand Setting")), ("Hand Hours", ("Hands", "Hand Hours")),
         ("Hand Hours", ("Hands", "Hand Hours")), ("Bezel Frame", ("Bezel Frame",)), ("", None)]


def pick(spec):
    return P.resolve(P.parse_spec(spec), PARTS)


def test_numbers_ranges_and_lists_count_from_one():
    assert pick("1") == [0]
    assert pick("2-4") == [1, 2, 3]
    assert pick("1, 5-6 ,3") == [0, 2, 4, 5]
    assert pick("3,3,2-3") == [1, 2]                                   # no duplicates, file order


def test_names_match_parts_and_folders_ignoring_case():
    assert pick("bezel frame") == [4]
    assert pick("Hand Hours") == [2, 3]                                # every part with that name
    assert pick("hands") == [1, 2, 3]                                  # a folder picks everything inside it
    assert pick('"Watch Face",6') == [0, 5]
    assert pick("Part 6") == [5]                                       # a part with no name is called Part N


def test_quotes_let_a_name_hold_a_comma_or_look_like_a_number():
    parts = [("Cap, small", None), ("12", None)]
    assert P.resolve(P.parse_spec('"Cap, small"'), parts) == [0]
    assert P.resolve(P.parse_spec('"12"'), parts) == [1]
    assert P.resolve(P.parse_spec("'Cap, small'"), parts) == [0]


def test_bad_lists_say_what_is_wrong():
    for bad, word in (("", "empty"), ("   ", "empty"), ("1,,2", "empty item"), ("0", "start at 1"), ("0-3", "start at 1"),
                      ("5-2", "backwards"), ('"open', "unclosed"), ("x" * 600, "too long")):
        with pytest.raises(ValueError, match=word):
            P.parse_spec(bad)
    with pytest.raises(ValueError, match="does not exist.*6 parts"):
        pick("7")
    with pytest.raises(ValueError, match="goes past the last part"):
        pick("4-9")
    with pytest.raises(ValueError) as e:
        pick("Strap")
    assert "no part or folder is named 'Strap'" in str(e.value) and "Bezel Frame" in str(e.value) and "Hands" in str(e.value)


def test_long_name_lists_are_cut_in_the_message():
    many = [(f"P{i}", None) for i in range(40)]
    with pytest.raises(ValueError, match="and 15 more"):
        P.resolve(P.parse_spec("nope"), many)


def test_spec_from_accepts_strings_and_lists():
    assert P.spec_from("1,2") == "1,2"
    assert P.spec_from([1, "Bezel Frame", 3]) == '1,"Bezel Frame",3'
    assert pick(P.spec_from([2, "Hand Hours"])) == [1, 2, 3]
    for bad in ([True], [1.5], [""], ['say "hi"'], 5, {"a": 1}, []):
        with pytest.raises(ValueError):
            P.spec_from(bad)


class _A:
    def __init__(self, name, path, vis=True):
        self._name, self._path, self.vis = name, path, vis

    def GetVisibility(self):
        return self.vis


class _V:
    """Stands in for the viewer: only the calls apply_to_viewer makes."""
    def __init__(self):
        self.actors = [_A(n, p) for n, p in PARTS]

    def isolate_parts(self, idxs):
        keep = set(idxs)
        for i, a in enumerate(self.actors):
            a.vis = i in keep

    def set_parts_visible(self, idxs, on):
        for i in idxs:
            self.actors[i].vis = bool(on)


def test_apply_shows_then_hides_and_reports():
    v = _V()
    assert P.apply_to_viewer(v, "Hands", None) == "showing 3 of 6 parts"
    assert [a.vis for a in v.actors] == [False, True, True, True, False, False]
    v = _V()
    assert P.apply_to_viewer(v, "1-4", "Hand Hours") == "showing 2 of 6 parts"
    v = _V()
    assert P.apply_to_viewer(v, None, "Hands") == "showing 3 of 6 parts"


def test_apply_refuses_to_hide_everything_and_bad_names():
    with pytest.raises(ValueError, match="nothing to render"):
        P.apply_to_viewer(_V(), None, "1-6")
    with pytest.raises(ValueError, match="no part or folder"):
        P.apply_to_viewer(_V(), "Strap", None)
