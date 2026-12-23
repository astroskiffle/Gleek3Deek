import formats


class _SP:
    def __init__(self):
        self.rep = {}

    def AddFragmentShaderReplacement(self, slot, first, code, second):
        self.rep[slot] = code

    def ClearFragmentShaderReplacement(self, slot, first):
        self.rep.pop(slot, None)


class _A:
    def __init__(self):
        self.sp = _SP()

    def GetShaderProperty(self):
        return self.sp


def test_matcap_untint_restores_the_matcap_colour_after_the_texture():
    a = _A()
    a._mc_untint = True
    formats.cutout_attach(a)
    code = a.sp.rep[formats.UNTINT_SLOT]
    # before VTK's own code for the slot, which scales the colour of see-through parts by their alpha: put back after it, the full
    # colour of every layer was added up and see-through parts came out near white
    assert code.index("if (gkMcOn) fragOutput0.rgb = gkMc;") < code.index(formats.UNTINT_SLOT) and formats.UNTINT_SLOT == "//VTK::DepthPeeling::Impl"
    assert formats.CUTOUT_SLOT not in a.sp.rep
    a._mc_untint = False                                     # back to the shaded view
    formats.cutout_attach(a)
    assert formats.UNTINT_SLOT not in a.sp.rep


def test_no_untint_code_when_the_flag_is_off():
    a = _A()
    a._mc_untint = False
    formats.cutout_attach(a)
    assert formats.CUTOUT_SLOT not in a.sp.rep and formats.UNTINT_SLOT not in a.sp.rep


def test_glass_edge_code_is_attached_with_the_parts_own_opacity():
    a = _A()
    a._glass = True
    a._glass_op = 0.25
    formats.cutout_attach(a)
    code = a.sp.rep[formats.CUTOUT_SLOT]
    assert "fragOutput0.a *= 0.2500;" in code and "geF" in code


def test_no_glass_code_when_the_part_is_not_flagged():
    a = _A()
    a._glass = False
    formats.cutout_attach(a)
    assert formats.CUTOUT_SLOT not in a.sp.rep
