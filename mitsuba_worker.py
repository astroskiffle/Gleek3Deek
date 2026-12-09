"""The ray tracer in a process of its own (packaged program).

Mitsuba is a compiled package that the packaged .exe loads from its `extras` folder. Loading it inside the program's own process
crashed it; started on its own it works. So the program starts this worker (`Gleek3Deek.exe mitsuba-worker PORT`, the
password on its standard input) and talks to it over a local connection: the parts and the light go in, finished pictures
come out. A crash of the ray tracer then ends only the worker; the program reports it and carries on.
"""
from __future__ import annotations

import sys


def _state(tr) -> dict:
    return {"denoise_ok": getattr(tr, "denoise_ok", True), "denoise_error": getattr(tr, "denoise_error", ""),
            "fast_light": getattr(tr, "fast_light", None), "mask_ok": getattr(tr, "mask_ok", True),
            "guided_ok": getattr(tr, "guided_ok", True), "guided_error": getattr(tr, "guided_error", "")}


def serve(conn, make_tracer) -> None:
    """Answer requests on `conn` until it closes. Each reply is ('ok', result, state) or ('err', text, state)."""
    tr = None
    while True:
        try:
            msg = conn.recv()
        except (EOFError, OSError):
            break
        cmd, args = msg[0], msg[1:]
        try:
            res = None
            if cmd == "init":
                tr = make_tracer(*args)
            elif cmd == "relight":
                tr.relight(*args)
            elif cmd == "set_light":
                res = tr.set_light(*args)
            elif cmd == "move":
                res = tr.move_parts(*args)
            elif cmd == "render":
                res = tr.render(*args)
            elif cmd == "guides":
                res = tr.guides(*args)
            elif cmd == "denoise":
                tr.denoise_ok = args[1]
                res = tr.denoise(args[0], args[2]) if len(args) > 2 and args[2] else tr.denoise(args[0])
            elif cmd == "close":
                if tr is not None:
                    tr.close()
                conn.send(("ok", None, {}))
                break
            else:
                raise ValueError(f"unknown request {cmd!r}")
            conn.send(("ok", res, _state(tr) if tr is not None else {}))
        except BaseException as e:
            try:
                conn.send(("err", f"{type(e).__name__}: {e}", _state(tr) if tr is not None else {}))
            except (OSError, ValueError):
                break
    try:
        conn.close()
    except OSError:
        pass


def main(argv: list) -> int:
    from multiprocessing.connection import Client
    port = int(argv[0])
    key = sys.stdin.buffer.read().strip()
    conn = Client(("127.0.0.1", port), authkey=key)

    def make(*a):
        import pt_backend
        return pt_backend.PathTracer(*a)
    serve(conn, make)
    return 0
