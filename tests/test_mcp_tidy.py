"""Tidying the output folder: a failed call leaves no empty folder, and the opt-in tool removes only empty ones (no Qt)."""
import json
import os
import time

import pytest

import mcp_core as core
import mcp_tidy as T
from mcp_core import Config, ToolError


@pytest.fixture
def cfg(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    return Config(roots=[str(tmp_path)], out=str(out), allow_tidy_out=True)


def old(path, minutes=60):
    t = time.time() - minutes * 60
    os.utime(path, (t, t))


def test_a_call_that_made_nothing_removes_its_own_empty_folder(cfg):
    d = core.new_out_dir(cfg, "m")
    (d / "01").mkdir()
    assert core.drop_if_empty(cfg, d) and not d.exists()
    keep = core.new_out_dir(cfg, "k")
    (keep / "01").mkdir()
    (keep / "01" / "a.png").write_bytes(b"x")
    assert not core.drop_if_empty(cfg, keep) and (keep / "01" / "a.png").exists()        # a file is never removed
    assert core.drop_if_empty(cfg, cfg.out) is False and cfg.out.exists()                # nor the output folder itself
    outside = cfg.roots[0] / "elsewhere"
    outside.mkdir()
    assert core.drop_if_empty(cfg, outside) is False and outside.exists()


def test_the_tool_is_off_by_default(cfg):
    cfg.allow_tidy_out = False
    with pytest.raises(ToolError, match="allow-tidy-out"):
        T.tidy_outputs(cfg)


def test_a_preview_lists_only_old_empty_trees_and_removes_nothing(cfg):
    out = cfg.out
    a = out / "a_empty"
    a.mkdir()
    (a / "sub" / "deeper").mkdir(parents=True)
    b = out / "b_has_file"
    (b / "sub").mkdir(parents=True)
    (b / "sub" / "f.png").write_bytes(b"x")
    c = out / "c_new_empty"
    c.mkdir()
    d = out / "d_empty_beside_file"
    d.mkdir()
    for p in (a, a / "sub", a / "sub" / "deeper", b, b / "sub", d):
        old(p)
    r = T.tidy_outputs(cfg)
    assert r["dry_run"] and r["empty_folders"] == 2 and r["folders"] == [str(a), str(d)]          # c is too new, b holds a file
    assert a.exists() and b.exists() and c.exists() and d.exists()
    assert not os.path.exists(out / T.LOG_NAME)


def test_applying_removes_empty_trees_only_and_logs_it(cfg):
    out = cfg.out
    a = out / "a_empty"
    (a / "sub").mkdir(parents=True)
    b = out / "b_has_file"
    b.mkdir()
    (b / "f.png").write_bytes(b"x")
    keep_sub = out / "c"
    (keep_sub / "empty").mkdir(parents=True)
    (keep_sub / "f.txt").write_text("x")
    for p in (a, a / "sub", b, keep_sub, keep_sub / "empty"):
        old(p)
    r = T.tidy_outputs(cfg, dry_run=False)
    assert r["removed"] == 2 or r["removed"] == 1
    assert not a.exists() and (b / "f.png").exists() and (keep_sub / "f.txt").exists()
    assert out.exists()
    line = json.loads(open(out / T.LOG_NAME, encoding="utf-8").read().splitlines()[-1])
    assert str(a) in line["removed"]


def test_links_and_a_minimum_age_are_respected(cfg, tmp_path):
    out = cfg.out
    target = tmp_path / "real_empty"
    target.mkdir()
    link = out / "link"
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):
        pytest.skip("no symbolic links here")
    holder = out / "holder"
    holder.mkdir()
    os.symlink(target, holder / "inner_link")
    for p in (holder, target):
        old(p)
    assert T.tidy_outputs(cfg, dry_run=False)["removed"] == 0
    assert target.exists() and os.path.islink(link) and os.path.islink(holder / "inner_link")
    fresh = out / "fresh"
    fresh.mkdir()
    assert T.tidy_outputs(cfg)["empty_folders"] == 0
    old(fresh, 5)
    assert T.tidy_outputs(cfg, min_age_minutes=1)["empty_folders"] == 1
    assert T.tidy_outputs(cfg, min_age_minutes=30)["empty_folders"] == 0


@pytest.mark.parametrize("kw", [{"dry_run": "yes"}, {"min_age_minutes": 0}, {"min_age_minutes": True}, {"limit": 0}])
def test_bad_values_are_refused(cfg, kw):
    with pytest.raises(ToolError):
        T.tidy_outputs(cfg, **kw)
