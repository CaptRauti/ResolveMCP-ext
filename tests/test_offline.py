"""Offline checks: everything that can be verified WITHOUT DaVinci Resolve.

This is what runs in CI on Windows, macOS and Linux. The live suites
(test_e2e, test_phase1, test_extras, test_camera) need a running Resolve Studio
and are skipped when it is absent, so a CI failure here always means a real
packaging or import defect rather than a missing application.

Run:
    python tests/test_offline.py
"""
import ast
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

PASS, FAIL = [], []


def check(label, cond, detail=""):
    (PASS if cond else FAIL).append(label)
    print(f"  {'PASS' if cond else 'FAIL'}  {label}" + (f"   [{detail}]" if detail else ""))


print("=== 1. Import ohne Resolve ===")
try:
    import server
    check("server importierbar ohne Resolve-Installation", True)
except Exception as exc:
    check("server importierbar ohne Resolve-Installation", False, f"{type(exc).__name__}: {exc}")
    print(f"\nPASS: {len(PASS)}   FAIL: {len(FAIL)}")
    sys.exit(1)

check("Version ist gesetzt", bool(getattr(server, "__version__", None)),
      str(getattr(server, "__version__", None)))

print("\n=== 2. DaVinciResolveScript wird NICHT beim Import geladen ===")
check("kein Resolve-Import auf Modulebene",
      "DaVinciResolveScript" not in sys.modules,
      "wichtig: sonst schlaegt 'pip install' gefolgt von 'resolve-ext --help' fehl")

print("\n=== 3. Tool-Registrierung ===")
tools = []
try:
    tm = getattr(server.mcp, "_tool_manager", None)
    if tm is not None:
        registered = tm.list_tools()
        tools = [t.name for t in registered]
except Exception as exc:
    print(f"    (Tool-Manager nicht lesbar: {exc})")

if tools:
    expected = {"effects", "clip_attrs", "export_frame", "folder_ops",
                "photo_albums", "node_graph", "project_extras",
                "camera_comparison", "clip_position", "thumbnails",
                "auto_color", "cdl", "jobs", "clone_media",
                "project_presets", "multicam", "render_preset_admin",
                "keyboard_presets", "resolve_ext_status"}
    missing = expected - set(tools)
    extra = set(tools) - expected
    check(f"{len(tools)} Tools registriert (erwartet {len(expected)})",
          len(tools) == len(expected), str(sorted(tools)))
    check("alle erwarteten Tools vorhanden", not missing, f"fehlen: {sorted(missing)}")
    check("keine unerwarteten Tools", not extra, f"unerwartet: {sorted(extra)}")
    # Call-shape parity: every tool must survive the generic
    # fn(action=..., params=...) call. resolve_ext_status was declared `()` and
    # blew up with TypeError on exactly that path (Paperclip RAU-154,
    # fixed in v1.1.1) — a defect no direct-call test can see.
    import inspect
    _bad = []
    for _name in sorted(expected):
        _fn = getattr(server, _name, None)
        if _fn is None:
            _bad.append(f"{_name}: missing")
            continue
        try:
            inspect.signature(_fn).bind(action=None, params={})
        except TypeError as _exc:
            _bad.append(f"{_name}: {_exc}")
    check("jedes Tool akzeptiert fn(action=..., params=...)", not _bad,
          "; ".join(_bad))
else:
    # Fallback: die Dekoratoren im Quelltext zaehlen
    src = open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
    n = src.count("@mcp.tool()")
    check(f"{n} @mcp.tool-Dekoratoren im Quelltext", n == 19, str(n))

print("\n=== 4. CLI ===")
import io
from contextlib import redirect_stdout

buf = io.StringIO()
with redirect_stdout(buf):
    rc = server.main(["--version"])
out = buf.getvalue().strip()
check("--version gibt 0 zurueck", rc == 0, f"rc={rc}")
check("--version nennt eine Version", server.__version__ in out, out)

buf = io.StringIO()
with redirect_stdout(buf):
    rc = server.main(["--help"])
check("--help gibt 0 zurueck", rc == 0, f"rc={rc}")
check("--help erklaert 'doctor'", "doctor" in buf.getvalue())

buf = io.StringIO()
with redirect_stdout(buf):
    rc = server.main(["gibtsnicht"])
check("unbekanntes Kommando gibt 2 zurueck", rc == 2, f"rc={rc}")

print("\n=== 5. Plattform-Pfadlogik ===")
paths = server.find_resolve_paths()
check("platform erkannt", paths.get("platform") in
      ("windows", "macos", "linux"), str(paths.get("platform")))
check("api_path gesetzt", bool(paths.get("api_path")), str(paths.get("api_path")))
check("lib_path gesetzt", bool(paths.get("lib_path")), str(paths.get("lib_path")))
check("modules_path haengt an api_path",
      bool(paths.get("modules_path")) and paths["modules_path"].startswith(paths["api_path"]),
      str(paths.get("modules_path")))

plat = paths["platform"]
if plat == "windows":
    check("Windows: api_path unter ProgramData",
          "ProgramData" in (paths["api_path"] or ""), paths["api_path"])
    check("Windows: lib_path ist eine .dll",
          (paths["lib_path"] or "").endswith("fusionscript.dll"), paths["lib_path"])
elif plat == "macos":
    check("macOS: api_path unter /Library/Application Support",
          "/Library/Application Support" in (paths["api_path"] or ""), paths["api_path"])
    check("macOS: lib_path ist eine .so",
          (paths["lib_path"] or "").endswith("fusionscript.so"), paths["lib_path"])
elif plat == "linux":
    check("Linux: api_path unter /opt/resolve",
          (paths["api_path"] or "").startswith("/opt/resolve"), paths["api_path"])
    check("Linux: lib_path ist eine .so",
          (paths["lib_path"] or "").endswith("fusionscript.so"), paths["lib_path"])

print("\n=== 6. Env-Override respektiert ===")
before = dict(os.environ)
try:
    if paths["api_path"] and os.path.isdir(paths["api_path"]):
        os.environ["RESOLVE_SCRIPT_API"] = paths["api_path"]
        p2 = server.find_resolve_paths()
        check("RESOLVE_SCRIPT_API wird uebernommen",
              p2["api_path"] == paths["api_path"], p2["api_path"])
    else:
        check("Env-Override-Test uebersprungen (kein Resolve installiert)", True)
finally:
    os.environ.clear()
    os.environ.update(before)

print("\n=== 7. apply_resolve_env ueberschreibt nichts ===")
sentinel = "/definitely/not/real/xyz"
os.environ["RESOLVE_SCRIPT_API"] = sentinel
try:
    server.apply_resolve_env()
    check("vorhandener RESOLVE_SCRIPT_API bleibt unangetastet",
          os.environ["RESOLVE_SCRIPT_API"] == sentinel,
          os.environ["RESOLVE_SCRIPT_API"])
finally:
    os.environ.pop("RESOLVE_SCRIPT_API", None)

print("\n=== 8. Reine Funktionen (kein Resolve noetig) ===")
for name, want in [("ace1.mp4", ("Insta360 AcePro", "Orange")),
                   ("go2.mov", ("Insta360 Go Ultra", "Green")),
                   ("luna1.mp4", ("Insta360 Luna Ultra", "Cyan")),
                   ("x5.mp4", ("Insta360 X5", "Blue")),
                   ("VID_20260614.mp4", ("Handy", "Gray")),
                   ("unrelated.mov", (None, None))]:
    got = server._camera_of(name)
    check(f"_camera_of({name!r}) -> {want[0]}", got == want, str(got))

print("\n=== 9. Beide MCP-SDK-Generationen (1.x FastMCP / 2.x MCPServer) ===")
# pyproject pins mcp<2, but a user's environment can already carry mcp 2.x,
# and then the pin does not save them: pip only warns. The server must import
# and list its tools on both SDK generations instead of dying with a
# ModuleNotFoundError before it can answer even `--version` or `doctor`.
check("SDK-Generation erkannt", getattr(server, "SDK_MAJOR", 0) in (1, 2),
      f"SDK_MAJOR={getattr(server, 'SDK_MAJOR', None)}")
check("Server-Objekt konstruiert", server.mcp is not None,
      type(server.mcp).__name__ if server.mcp is not None else "None")

# The tool surface is what the client sees, so prove it survives the SDK
# switch by driving a real stdio handshake against a child process.
import json
import subprocess

_child = subprocess.Popen(
    [sys.executable, os.path.join(ROOT, "server.py")],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    text=True, encoding="utf-8", errors="replace", bufsize=1, cwd=ROOT)
# text=True alone takes the platform default, which is cp1252 on Windows: the
# tool descriptions carry non-ASCII characters (an em dash, arrows), and the
# reader then dies with UnicodeDecodeError('charmap') while Linux and macOS
# pass. Pin UTF-8 in BOTH directions so the handshake tests the protocol and
# not the console codepage. Reproduced in CI on windows-latest/py3.12 and 3.10,
# 22.11.2026; the fix is the encoding argument, not a change to the docs.


def _rpc(obj, want_id):
    """Send one message and wait for its reply (None on EOF).

    The handshake must be interactive. Writing initialize, initialized and
    tools/list as one burst and closing stdin races the shutdown, and the
    tools/list reply is then sometimes lost (measured on mcp 1.30: 2 of 6
    runs). A real client keeps the pipe open and waits per request — that
    form was 6 of 6 on both SDK generations.
    """
    _child.stdin.write(json.dumps(obj) + "\n")
    _child.stdin.flush()
    while True:
        _line = _child.stdout.readline()
        if not _line:
            return None
        try:
            _obj = json.loads(_line)
        except Exception:
            continue
        if _obj.get("id") == want_id:
            return _obj


try:
    _init = _rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "test_offline", "version": "0"}}}, 1)
    _child.stdin.write(json.dumps(
        {"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
    _child.stdin.flush()
    _list = _rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list",
                  "params": {}}, 2)
    _info = ((_init or {}).get("result") or {}).get("serverInfo") or {}
    _names = sorted(t["name"] for t in
                    ((_list or {}).get("result") or {}).get("tools") or [])
    check("stdio-Handshake antwortet mit serverInfo", bool(_info), str(_info))
    check("serverInfo meldet den Namen ResolveMCP-ext",
          _info.get("name") == "ResolveMCP-ext", str(_info.get("name")))
    check("serverInfo traegt eine Version (nicht leer wie mcp 2.x ohne version=)",
          bool(_info.get("version")), str(_info.get("version")))
    check(f"tools/list liefert 19 Tools (SDK {getattr(server, 'SDK_MAJOR', '?')})",
          len(_names) == 19, str(_names))
except Exception as exc:  # pragma: no cover
    check("stdio-Handshake laeuft", False, f"{type(exc).__name__}: {exc}")
finally:
    _child.kill()


print("\n=== 10. Stale-Handle-Erkennung (kein Resolve noetig) ===")
# Resolve's proxy does not survive its process: calls on a cached handle either
# raise "'NoneType' object is not callable" or quietly return None. Trusting
# "no exception" cached the quiet flavour forever, so the server looked broken
# until the process was killed by hand - even though a fresh scriptapp() would
# have worked. Both flavours must be dropped.
class _QuietDead:
    """Stale proxy: the call succeeds and returns None."""
    def GetProductName(self):
        return None


class _RaisingDead:
    """Stale proxy, documented shape: the method slot itself is gone."""
    GetProductName = None


class _Live:
    def GetProductName(self):
        return "DaVinci Resolve Studio"


check("_is_live(None) ist False", server._is_live(None) is False)
check("_is_live(stiller toter Proxy) ist False",
      server._is_live(_QuietDead()) is False)
check("_is_live(werfender toter Proxy) ist False",
      server._is_live(_RaisingDead()) is False)
check("_is_live(lebender Proxy) ist True", server._is_live(_Live()) is True)
check("_is_live(Objekt ohne GetProductName) ist False",
      server._is_live(object()) is False)

_saved = server._RESOLVE
try:
    for _label, _corpse in (("still", _QuietDead()), ("werfend", _RaisingDead())):
        server._RESOLVE = _corpse
        _got = server._connect()
        check(f"toter Proxy ({_label}) wird nicht zurueckgegeben",
              not isinstance(_got, type(_corpse)))
        check(f"toter Proxy ({_label}) wird nicht gecacht",
              not isinstance(server._RESOLVE, type(_corpse)))

    _lv = _Live()
    server._RESOLVE = _lv
    check("lebender Proxy wird behalten", server._connect() is _lv)
    check("Cache endet nie mit einer Leiche",
          server._RESOLVE is None or server._is_live(server._RESOLVE))
finally:
    server._RESOLVE = _saved


print("\n=== 10b. Parameter-Vorpruefung (jedes Tool, ohne Resolve) ===")
# Why this exists: the v1.1.1 defect (resolve_ext_status declared without
# action/params) stayed green because the suite called tools DIRECTLY and never
# on the path a foreign caller takes. Same blind spot here - a tool that dies
# with ValueError/AttributeError on a bad parameter returns no answer at all,
# it raises, and the caller sees a transport error instead of a message. So
# every tool is driven through its real signature with hostile params, with
# Resolve forced absent: the pre-flight must answer, never raise.
_saved_connect = server._connect
_saved_resolve = server._RESOLVE
server._connect = lambda: None
server._RESOLVE = None
try:
    _hostile = [
        ("params=[] (kein Objekt)", "info", []),
        ('params="x" (kein Objekt)', "info", "x"),
        ("track_index='one'", "info", {"track_index": "one"}),
        ("track_index='' (leer)", "info", {"track_index": ""}),
        ("track_index=True", "info", {"track_index": True}),
        ("track_index=0", "info", {"track_index": 0}),
        ("track_index=-2", "info", {"track_index": -2}),
        ("track_index=1.5", "info", {"track_index": 1.5}),
        ("track_type='Video'", "info", {"track_type": "Video"}),
        ("node_index='zwei'", "label", {"node_index": "zwei"}),
        ("frame_offset='x'", "timeline", {"frame_offset": "x"}),
        ("start_frame='abc'", "set", {"start_frame": "abc"}),
    ]
    _raised, _silent, _checked = [], [], 0
    for _tool in sorted(expected):
        _fn = getattr(server, _tool, None)
        if _fn is None or _tool == "resolve_ext_status":
            continue
        for _label, _act, _prm in _hostile:
            _checked += 1
            try:
                _res = _fn(action=_act, params=_prm)
            except Exception as _exc:  # noqa: BLE001 - that is the defect
                _raised.append(f"{_tool}/{_label}: {type(_exc).__name__}: {_exc}")
                continue
            if not isinstance(_res, dict) or not _res.get("error"):
                _silent.append(f"{_tool}/{_label}: {_res!r}")
    check(f"{_checked} feindliche Parameter-Aufrufe werfen keine Exception",
          not _raised, "; ".join(_raised[:4]))
    check("jeder feindliche Aufruf liefert {'error': ...} statt Erfolg",
          not _silent, "; ".join(_silent[:4]))

    # The useful answers must survive: a numeric string is still accepted,
    # and a well-formed call reaches the connection gate, not the param gate.
    _good = server.clip_position(action="get", params={"track_index": "2"})
    check("numerischer String wird weiter akzeptiert (kein Param-Fehler)",
          isinstance(_good, dict) and "Parameter 'track_index'" not in
          str(_good.get("error", "")), str(_good)[:120])
    check("gueltiger Aufruf erreicht das Verbindungs-Gate",
          isinstance(_good, dict) and "Not connected" in str(_good.get("error", "")),
          str(_good)[:120])

    # _num directly: the coercion contract the tools rely on.
    check("_num('3') -> 3", server._num({"x": "3"}, "x") == 3)
    check("_num(3.0) -> 3.0", server._num({"x": 3.0}, "x") == 3.0)
    check("_num(None, default=1) -> 1", server._num({"x": None}, "x", 1) == 1)
    check("_num(fehlt, default=1) -> 1", server._num({}, "x", 1) == 1)
    for _bad in ("one", "", True, [1], {"a": 1}):
        try:
            server._num({"x": _bad}, "x")
            check(f"_num({_bad!r}) wird abgelehnt", False)
        except server._ParamError:
            check(f"_num({_bad!r}) wird abgelehnt", True)
finally:
    server._connect = _saved_connect
    server._RESOLVE = _saved_resolve


print("\n=== 10c. Ja/Nein-Parameter (bool() Falle) ===")
# Why this exists: bool("false") is True. Parameters read that way got the
# OPPOSITE of what was asked, silently - measured on v1.1.2: node_graph
# enable enabled="off" switched the node ON, effects set_enabled enabled="no"
# switched the effect ON, project_presets dry_run="false" still answered
# dry_run=true. Words are now honoured, real booleans pass through, and
# anything else is refused with the reason.
try:
    check('_bool("false") -> False', server._bool({"x": "false"}, "x") is False)
    check('_bool("off") -> False', server._bool({"x": "off"}, "x") is False)
    check('_bool("NO") -> False (case-insensitive)', server._bool({"x": "NO"}, "x") is False)
    check('_bool("true") -> True', server._bool({"x": "true"}, "x") is True)
    check('_bool("  yes ") -> True', server._bool({"x": "  yes "}, "x") is True)
    check("_bool(0) -> False", server._bool({"x": 0}, "x") is False)
    check("_bool(1) -> True", server._bool({"x": 1}, "x") is True)
    check("_bool(False) -> False", server._bool({"x": False}, "x") is False)
    check("_bool(fehlt, default=True) -> True", server._bool({}, "x", True) is True)
    _refused = []
    for _bad in ("maybe", [1], {"a": 1}, 2, -1):
        try:
            server._bool({"x": _bad}, "x")
            _refused.append(repr(_bad))
        except server._BoolError:
            pass
    check("unbekannte Ja/Nein-Werte werden abgelehnt", not _refused, ", ".join(_refused))
    _bp = server._check_params("t", "a", {"enabled": "off"})
    check("_check_params laesst enabled='off' durch (gueltig)", _bp is None, str(_bp))
    _bp = server._check_params("t", "a", {"dry_run": "maybe"})
    check("_check_params lehnt dry_run='maybe' ab",
          isinstance(_bp, dict) and "dry_run" in str(_bp.get("error", "")), str(_bp))
    _bp = server._check_params("t", "a", {"scale": "half"})
    check("_check_params lehnt scale='half' ab",
          isinstance(_bp, dict) and "scale" in str(_bp.get("error", "")), str(_bp))
except AttributeError as _exc:
    check(f"_bool vorhanden ({_exc})", False)

_saved_connect_b = server._connect


class _TL:
    def __init__(self):
        self.state = True
        self.calls = []

    def GetIsEnabled(self):
        return self.state

    def SetIsEnabled(self, v):
        self.calls.append(v)
        self.state = bool(v)
        return True


class _Proj:
    def __init__(self):
        self.tl = _TL()

    def GetCurrentTimeline(self):
        return self.tl

    def GetName(self):
        return "OFFLINE"


class _PM:
    def __init__(self):
        self.p = _Proj()

    def GetCurrentProject(self):
        return self.p


class _App:
    def __init__(self):
        self.pm = _PM()

    def GetProductName(self):
        return "DaVinci Resolve"

    def GetProjectManager(self):
        return self.pm


try:
    _app = _App()
    server._connect = lambda: _app
    _r = server.clip_position(action="enabled", params={"enabled": "no"})
    check("clip_position enabled='no' schaltet wirklich AUS",
          _app.pm.p.tl.calls[-1:] == [False],
          f"SetIsEnabled sah {_app.pm.p.tl.calls[-1:]}, Antwort {_r}")
    _r = server.clip_position(action="enabled", params={"enabled": "maybe"})
    check("clip_position enabled='maybe' liefert error, schaltet nichts",
          isinstance(_r, dict) and "error" in _r and len(_app.pm.p.tl.calls) == 1,
          str(_r)[:120])
finally:
    server._connect = _saved_connect_b


print("\n=== 11. Alle Quelldateien parsen ===")
for base, _dirs, files in os.walk(ROOT):
    if ".git" in base or "__pycache__" in base:
        continue
    for f in files:
        if not f.endswith(".py"):
            continue
        fp = os.path.join(base, f)
        rel = os.path.relpath(fp, ROOT)
        try:
            ast.parse(open(fp, encoding="utf-8").read())
            check(f"{rel} syntaktisch ok", True)
        except SyntaxError as exc:
            check(f"{rel} syntaktisch ok", False, f"Zeile {exc.lineno}: {exc.msg}")

print(f"\n{'='*62}\nPASS: {len(PASS)}   FAIL: {len(FAIL)}")
if FAIL:
    print("Fehlgeschlagen:")
    for f in FAIL:
        print("   -", f)
print("=" * 62)
sys.exit(1 if FAIL else 0)
