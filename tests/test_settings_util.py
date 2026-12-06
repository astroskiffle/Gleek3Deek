from settings_util import parse_bool, setting_bool


class S:
    def __init__(self, d): self.d = d
    def value(self, k, default=None): return self.d.get(k, default)


def test_parse_bool():
    assert parse_bool(True) and parse_bool("True") and parse_bool("1") and parse_bool(" true ")
    assert not parse_bool(False) and not parse_bool("false") and not parse_bool("") and not parse_bool("0")
    assert parse_bool(None, True) and not parse_bool(None)


def test_setting_bool_defaults_and_values():
    s = S({"a": "true", "b": "false", "c": True})
    assert setting_bool(s, "a") and not setting_bool(s, "b") and setting_bool(s, "c")
    assert setting_bool(s, "missing", True) and not setting_bool(s, "missing", False)
