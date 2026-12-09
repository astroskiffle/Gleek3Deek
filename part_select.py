"""Choosing parts for a render: by number (as in the Parts tab and the audit's part list, counting from 1), by range, or by name.

A spec is a comma list such as  1,15-17,"Bezel Frame",Hands  : numbers, ranges, and names. A name matches every part with that
name and every part inside a folder (group) of that name in the file; it ignores case. Quote a name that contains a comma.
Pure logic with no viewer or Qt, so it is easy to test; `apply_to_viewer` is the one function that touches the viewer."""
from __future__ import annotations

import re

MAX_SPEC = 500
_RANGE = re.compile(r"^(\d+)\s*-\s*(\d+)$")


def parse_spec(text) -> list:
    """Tokens: ("num", n) | ("range", a, b) | ("name", s). Raises ValueError for an empty list, a number below 1, a backwards range,
    an empty item or an unclosed quote."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("the parts list is empty: give numbers, ranges or names, e.g. 1,15-17,\"Bezel Frame\"")
    if len(text) > MAX_SPEC:
        raise ValueError(f"the parts list is too long (more than {MAX_SPEC} characters)")
    items, cur, quote, was_quoted = [], [], None, False
    for ch in text:
        if quote:
            if ch == quote:
                quote = None
            else:
                cur.append(ch)
        elif ch in "\"'":
            quote, was_quoted = ch, True
        elif ch == ",":
            items.append(("".join(cur), was_quoted))
            cur, was_quoted = [], False
        else:
            cur.append(ch)
    if quote:
        raise ValueError("the parts list has an unclosed quote")
    items.append(("".join(cur), was_quoted))
    out = []
    for raw, quoted in items:
        s = raw if quoted else raw.strip()
        if not s.strip():
            raise ValueError("the parts list has an empty item (a stray comma?)")
        if not quoted and s.isdigit():
            if int(s) < 1:
                raise ValueError("part numbers start at 1")
            out.append(("num", int(s)))
            continue
        m = None if quoted else _RANGE.match(s)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a < 1:
                raise ValueError("part numbers start at 1")
            if a > b:
                raise ValueError(f"the range {a}-{b} runs backwards")
            out.append(("range", a, b))
            continue
        out.append(("name", s.strip()))
    return out


def part_name(i: int, name, path) -> str:
    """The name shown for part i (from 0): its own, else the last folder of its place in the file, else 'Part N'."""
    return name or (path[-1] if path else f"Part {i + 1}")


def resolve(tokens: list, parts: list) -> list:
    """The 0-based indices the tokens pick, in file order. `parts` is [(name, path or None), ...]. Raises ValueError, in words a user
    can act on, for a number that does not exist or a name that matches nothing."""
    n = len(parts)
    want = set()
    for t in tokens:
        if t[0] == "num":
            if t[1] > n:
                raise ValueError(f"part {t[1]} does not exist: the model has {n} part{'s' if n != 1 else ''} (numbered from 1)")
            want.add(t[1] - 1)
        elif t[0] == "range":
            if t[2] > n:
                raise ValueError(f"the range {t[1]}-{t[2]} goes past the last part: the model has {n} part{'s' if n != 1 else ''}")
            want.update(range(t[1] - 1, t[2]))
        else:
            key = t[1].casefold()
            hit = [i for i, (nm, path) in enumerate(parts)
                   if part_name(i, nm, path).casefold() == key or any(str(x).casefold() == key for x in (path or ()))]
            if not hit:
                names = []
                for i, (nm, path) in enumerate(parts):
                    for x in [part_name(i, nm, path), *(path or ())]:
                        if x not in names:
                            names.append(x)
                more = f", and {len(names) - 25} more" if len(names) > 25 else ""
                raise ValueError(f"no part or folder is named '{t[1]}'. Names in this model: {', '.join(names[:25])}{more}")
            want.update(hit)
    return sorted(want)


def spec_from(value, what: str = "parts") -> str:
    """A spec string from what a tool call gave: a string as it is, or a list of numbers and names. Raises ValueError for anything else."""
    if isinstance(value, str):
        s = value
    elif isinstance(value, (list, tuple)):
        bits = []
        for x in value:
            if isinstance(x, bool):
                raise ValueError(f"{what} must be numbers or names")
            if isinstance(x, int):
                bits.append(str(x))
            elif isinstance(x, str) and x.strip():
                if '"' in x:
                    raise ValueError(f"{what}: a name cannot contain a double quote")
                bits.append(f'"{x}"')
            else:
                raise ValueError(f"{what} must be numbers or names")
        s = ",".join(bits)
    else:
        raise ValueError(f"{what} must be a list of numbers and names, or one comma-separated string")
    parse_spec(s)                                                   # refuse a bad list up front
    return s


def apply_to_viewer(v, show: str | None, hide: str | None) -> str:
    """Show only the `show` parts, then hide the `hide` parts, using the viewer's own isolate and hide calls (so sections and
    framing stay in step). Returns 'showing X of N parts'. Raises ValueError for a bad list or if nothing would be left."""
    parts = [(getattr(a, "_name", "") or "", getattr(a, "_path", None)) for a in v.actors]
    n = len(parts)
    if show:
        v.isolate_parts(resolve(parse_spec(show), parts))
    if hide:
        v.set_parts_visible(resolve(parse_spec(hide), parts), False)
    shown = sum(1 for a in v.actors if a.GetVisibility())
    if shown == 0:
        raise ValueError("every part is hidden, so there is nothing to render")
    return f"showing {shown} of {n} part{'s' if n != 1 else ''}"
