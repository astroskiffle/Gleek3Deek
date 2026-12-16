"""Per-part material override (Parts tab > Material): colour, metallic and roughness set by hand on one or more parts.
Runs the real DefaultMaterialMixin methods against plain mock actors, with no VTK or Qt involved."""
from unittest.mock import MagicMock

from viewer_defmat import DEFAULT_PBR, DefaultMaterialMixin


class _V(DefaultMaterialMixin):
    """Just enough of a Viewer for these methods: a list of actors and a render window."""
    def __init__(self, n=2):
        self.actors = [MagicMock() for _ in range(n)]
        for a in self.actors:
            a.GetProperty.return_value.GetColor.return_value = (0.5, 0.5, 0.5)
            del a._pbr                                   # a MagicMock auto-creates attributes; start with none set
            del a._pbr_map
            del a._pbr_raster
            del a._matedit_orig
        self.rw = MagicMock()


def test_part_material_values_falls_back_to_the_default_pbr_when_the_part_has_none():
    v = _V(1)
    vals = v.part_material_values(0)
    assert (vals["metal"], vals["rough"]) == DEFAULT_PBR
    assert vals["colour"].lower() in ("#808080", "#7f7f7f")   # rounding of 0.5*255 may go either way
    assert vals["edited"] is False


def test_part_material_values_is_none_for_an_out_of_range_index():
    v = _V(1)
    assert v.part_material_values(5) is None
    assert v.part_material_values(-1) is None


def test_set_parts_material_updates_pbr_and_snapshots_the_original_once():
    v = _V(2)
    v.actors[0]._pbr = (0.2, 0.4)
    v.set_parts_material([0, 1], metal=0.9, rough=0.1)
    assert v.actors[0]._pbr == (0.9, 0.1)
    assert v.actors[1]._pbr == (0.9, 0.1)
    orig0 = v.actors[0]._matedit_orig
    assert orig0[1] == (0.2, 0.4)                         # the part's _pbr as it was before the first edit
    v.rw.Render.assert_called()
    # editing again must not overwrite the snapshot
    v.set_parts_material([0], metal=0.5, rough=0.5)
    assert v.actors[0]._matedit_orig is orig0


def test_set_parts_material_recalibrates_an_existing_per_pixel_map_and_clears_the_raster_override():
    v = _V(1)
    a = v.actors[0]
    a._pbr_map = (0.1, 0.2)
    a._pbr_raster = (0.3, 0.3)
    v.set_parts_material([0], metal=0.7, rough=0.6)
    assert a._pbr_map == (0.7, 0.6)
    assert not hasattr(a, "_pbr_raster")


def test_set_parts_material_colour_only_leaves_pbr_untouched():
    v = _V(1)
    a = v.actors[0]
    a._pbr = (0.2, 0.4)
    v.set_parts_material([0], colour="#FF0000")
    a.GetProperty.return_value.SetColor.assert_called()
    assert a._pbr == (0.2, 0.4)


def test_reset_parts_material_puts_back_what_was_there_before_any_edit():
    v = _V(1)
    a = v.actors[0]
    a._pbr = (0.1, 0.9)
    v.set_parts_material([0], metal=0.8, rough=0.2)
    assert v.parts_material_edited([0]) is True
    v.reset_parts_material([0])
    assert a._pbr == (0.1, 0.9)
    assert not hasattr(a, "_matedit_orig")
    assert v.parts_material_edited([0]) is False


def test_reset_parts_material_on_an_untouched_part_does_nothing():
    v = _V(1)
    v.reset_parts_material([0])                           # no snapshot exists: must not raise
    v.rw.Render.assert_not_called()


def test_parts_material_edited_ignores_out_of_range_indices():
    v = _V(1)
    assert v.parts_material_edited([0, 5]) is False
