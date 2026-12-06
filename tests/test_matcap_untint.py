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
    code = a.sp.rep[formats.CUTOUT_SLOT]
    assert "if (gkMcOn) fragOutput0.rgb = gkMc;" in code


def test_no_untint_code_when_the_flag_is_off():
    a = _A()
    a._mc_untint = False
    formats.cutout_attach(a)
    assert formats.CUTOUT_SLOT not in a.sp.rep
