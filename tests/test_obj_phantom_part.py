"""An exported OBJ with a material loads as one part, not an empty part plus the real one."""
import pytest

pytest.importorskip("PySide6")
import formats
from tests.test_export_obj import mat, part
from exporters import write_obj_scene

if getattr(formats, "vtkOBJImporter", None) is None or type(formats.vtkOBJImporter).__name__ == "MagicMock":
    pytest.skip("needs the real VTK", allow_module_level=True)


def test_material_part_loads_without_an_empty_first_part(tmp_path):
    p = tmp_path / "kit.obj"
    write_obj_scene([part("Door", material=0)], {0: mat("Metal", tex=False)}, str(p), True)
    acts = formats.load_scene(str(p))
    cells = [formats._mapper_data(a.GetMapper()).GetNumberOfCells() for a in acts]
    assert len(acts) == 1 and cells[0] > 0
