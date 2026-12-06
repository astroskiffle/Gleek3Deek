"""Gleek3Deek notes report: turn a model's notes into one file you can send or print.

HTML: one self-contained page (styles inline, snapshots embedded as pictures), readable in any browser, printable to PDF.
Markdown: text only, for pasting into a ticket or an e-mail. No Qt here: this module is pure Python so it can be tested
without a window. The snapshots are made by the viewer (see viewer_pins.note_snapshots) and handed in as JPEG bytes."""
from __future__ import annotations

import base64
import re
import time
import urllib.parse
from html import escape

OPEN, RESOLVED = "open", "resolved"
MAILTO_BODY_MAX = 1200                      # mail clients cut long links; the report itself travels as an attachment


def when(stamp: str) -> str:
    return str(stamp or "").replace("T", " ")[:16]


def pin_numbers(notes: list) -> dict:
    """note id -> pin number, the same numbers the pins carry on the model (creation order among pinned notes)."""
    pinned = sorted((n for n in notes if n.get("pin")), key=lambda n: str(n.get("created", "")))
    return {n["id"]: i + 1 for i, n in enumerate(pinned)}


def select_notes(notes: list, include_resolved: bool = True) -> list:
    """The notes for a report: open ones first, then resolved, each group oldest first."""
    keep = [n for n in notes if include_resolved or n.get("status") != RESOLVED]
    keep.sort(key=lambda n: (n.get("status") == RESOLVED, str(n.get("created", ""))))
    return keep


def safe_stem(name: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", str(name or "model")).strip(" .")
    return s or "model"


def _para(text: str) -> str:
    return escape(str(text or "")).replace("\n", "<br>")


def _img(data) -> str:
    if not data:
        return ""
    return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")


CSS = """
:root { color-scheme: light dark; --bg:#ffffff; --fg:#1c2128; --muted:#667085; --line:#d9dee5; --card:#f6f8fa;
        --open:#e8903a; --done:#4f9a62; }
@media (prefers-color-scheme: dark) { :root { --bg:#14181e; --fg:#e3e8ee; --muted:#9aa5b2; --line:#2a323d; --card:#1b2028; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--fg); font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; }
main { max-width:860px; margin:0 auto; padding:28px 20px 60px; }
h1 { font-size:24px; margin:0 0 4px; } h2 { font-size:17px; margin:30px 0 10px; }
.meta { color:var(--muted); font-size:13px; } .sum { margin:14px 0; }
.overview { width:100%; border:1px solid var(--line); border-radius:8px; margin-top:14px; }
.note { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:14px 16px; margin:0 0 14px;
        break-inside:avoid; }
.head { display:flex; align-items:center; gap:10px; margin-bottom:6px; flex-wrap:wrap; }
.badge { min-width:26px; height:26px; border-radius:13px; display:inline-flex; align-items:center; justify-content:center;
         color:#fff; font-weight:700; font-size:13px; background:var(--open); padding:0 6px; }
.note.resolved .badge { background:var(--done); } .note .badge.nopin { background:var(--line); color:var(--muted); }
.status { font-size:12px; font-weight:600; border-radius:999px; padding:1px 9px; border:1px solid var(--open); color:var(--open); }
.note.resolved .status { border-color:var(--done); color:var(--done); }
.text { margin:4px 0 8px; } .part { font-size:13px; color:var(--muted); }
.shot { width:100%; max-width:640px; border:1px solid var(--line); border-radius:8px; margin:8px 0 2px; display:block; }
.reply { margin:8px 0 0 14px; padding-left:12px; border-left:3px solid var(--line); }
.reply .who { font-size:13px; color:var(--muted); }
@media print { body { background:#fff; color:#000; } .note { background:#fff; } }
"""


def html_report(model_name: str, notes: list, images: dict | None = None, overview=None, author: str = "",
                include_resolved: bool = True, generated: str = "") -> str:
    """The notes as one HTML page. `images` maps note id -> JPEG bytes of that note's view; `overview` is a JPEG of the whole model."""
    images = images or {}
    nums = pin_numbers(notes)
    shown = select_notes(notes, include_resolved)
    o = sum(1 for n in notes if n.get("status") != RESOLVED)
    r = len(notes) - o
    stamp = generated or time.strftime("%Y-%m-%d %H:%M")
    parts = [f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
             f"<title>Notes: {escape(model_name)}</title><style>{CSS}</style></head><body><main>",
             f"<h1>Review notes: {escape(model_name)}</h1>",
             f"<div class='meta'>Made {escape(stamp)}" + (f" by {escape(author)}" if author else "") + " with Gleek3Deek</div>",
             f"<p class='sum'><b>{o}</b> open &middot; <b>{r}</b> resolved"
             + ("" if include_resolved or not r else " (resolved notes left out)") + "</p>"]
    if overview:
        parts.append(f"<img class='overview' alt='The model with its pins' src='{_img(overview)}'>")
    if not shown:
        parts.append("<p class='meta'>There are no notes to show.</p>")
    group = None
    for n in shown:
        done = n.get("status") == RESOLVED
        if group != done:
            group = done
            parts.append("<h2>" + ("Resolved" if done else "Open") + "</h2>")
        num = nums.get(n["id"])
        badge = f"<span class='badge'>{num}</span>" if num else "<span class='badge nopin' title='No pin'>&ndash;</span>"
        part = (n.get("part") or {}).get("name")
        parts.append(f"<section class='note {'resolved' if done else 'open'}'><div class='head'>{badge}"
                     f"<b>{escape(str(n.get('author', '')))}</b><span class='meta'>{escape(when(n.get('created')))}</span>"
                     f"<span class='status'>{'Resolved' if done else 'Open'}</span></div>"
                     f"<div class='text'>{_para(n.get('text'))}</div>")
        if part:
            parts.append(f"<div class='part'>Part: {escape(str(part))}</div>")
        if images.get(n["id"]):
            parts.append(f"<img class='shot' alt='View of note {num or ''}' src='{_img(images[n['id']])}'>")
        for rep in n.get("replies", []):
            parts.append(f"<div class='reply'><div class='who'><b>{escape(str(rep.get('author', '')))}</b> "
                         f"{escape(when(rep.get('created')))}</div>{_para(rep.get('text'))}</div>")
        if done and n.get("resolved_by"):
            parts.append(f"<div class='part'>Resolved by {escape(str(n['resolved_by']))} {escape(when(n.get('resolved_at')))}</div>")
        parts.append("</section>")
    parts.append("</main></body></html>")
    return "".join(parts)


def markdown_report(model_name: str, notes: list, author: str = "", include_resolved: bool = True, generated: str = "") -> str:
    """The notes as Markdown (text only)."""
    nums = pin_numbers(notes)
    shown = select_notes(notes, include_resolved)
    o = sum(1 for n in notes if n.get("status") != RESOLVED)
    lines = [f"# Review notes: {model_name}", "",
             f"Made {generated or time.strftime('%Y-%m-%d %H:%M')}" + (f" by {author}" if author else "") + " with Gleek3Deek",
             "", f"**{o}** open, **{len(notes) - o}** resolved", ""]
    group = None
    for n in shown:
        done = n.get("status") == RESOLVED
        if group != done:
            group = done
            lines += ["## " + ("Resolved" if done else "Open"), ""]
        num = nums.get(n["id"])
        part = (n.get("part") or {}).get("name")
        head = (f"**Pin {num}** " if num else "") + f"{n.get('author', '')}, {when(n.get('created'))}"
        lines.append(f"- {head}" + (f" (part: {part})" if part else ""))
        for ln in str(n.get("text", "")).split("\n"):
            lines.append(f"  {ln}" if ln.strip() else "")
        for rep in n.get("replies", []):
            lines.append(f"  - *{rep.get('author', '')}, {when(rep.get('created'))}:* " + " ".join(str(rep.get("text", "")).split()))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def mailto_url(subject: str, body: str, to: str = "") -> str:
    """A mailto: link. Mail clients cannot be given an attachment this way, so the body says to attach the file."""
    body = body[:MAILTO_BODY_MAX]
    q = urllib.parse.urlencode({"subject": subject, "body": body}, quote_via=urllib.parse.quote)
    return f"mailto:{urllib.parse.quote(to)}?{q}"
