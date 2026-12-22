"""Comparing a model before and after it went through another tool (gleek_compare_roundtrip).

Unlike gleek_compare_models (which renders pictures of both and needs a desktop session), this only reads the two
files' JSON and accessor metadata -- no Qt, no VTK, no rendering -- the same pure approach asset_checks.py already
uses for gleek_inspect's `lint` section, just run on two files instead of one. Needs no permission flag: read-only,
same as gleek_inspect.
"""
from __future__ import annotations

import asset_checks
from mcp_core import Config, check_readable


def compare_roundtrip(cfg: Config, before: str, after: str) -> dict:
    before_real = str(check_readable(cfg, before))
    after_real = str(check_readable(cfg, after))
    result = asset_checks.check_roundtrip(before_real, after_real)
    result["ok"] = True
    result["before"] = before_real
    result["after"] = after_real
    return result
