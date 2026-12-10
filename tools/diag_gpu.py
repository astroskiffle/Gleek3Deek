"""Why does Windows give Gleek3Deek the integrated graphics card? Writes diag_gpu_out.txt next to this file."""
import os, subprocess, sys

out = []
def p(*a):
    out.append(" ".join(str(x) for x in a))

def run(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30, shell=isinstance(cmd, str))
        return (r.stdout + r.stderr).strip()
    except Exception as e:
        return f"(could not run: {e})"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the project folder: this script lives in tools/
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import gpu_pref
p("python", sys.version.split()[0], "| executable:", sys.executable, "| base:", getattr(sys, "_base_executable", ""))
p("running exe:", gpu_pref.running_exe())
p("")
p("Preference Windows holds for each program path we would register (empty = none):")
for q in gpu_pref.candidate_paths():
    p("  ", q, "->", repr(gpu_pref.current_preference(q)))
p("")
p("Everything stored in HKCU\\" + gpu_pref.KEY + ":")
try:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, gpu_pref.KEY) as k:
        i = 0
        while True:
            try:
                n, v, _ = winreg.EnumValue(k, i)
            except OSError:
                break
            p("  ", n, "=", v)
            i += 1
except Exception as e:
    p("   (none or unreadable:", e, ")")
p("")
p("Graphics adapters:")
p(run('powershell -NoProfile -Command "Get-CimInstance Win32_VideoController | Select-Object Name,Status,DriverVersion,CurrentHorizontalResolution | Format-List"'))
p("")
p("nvidia-smi:")
p(run(["nvidia-smi", "--query-gpu=name,driver_version,display_mode,display_active,utilization.gpu", "--format=csv"]))
p("")
p("Power:")
p(run('powershell -NoProfile -Command "(Get-CimInstance Win32_Battery | Select-Object BatteryStatus,EstimatedChargeRemaining | Format-List | Out-String); powercfg /getactivescheme"'))
p("")
p("OpenGL (what Qt/VTK get in a plain window):")
try:
    from PySide6.QtGui import QOffscreenSurface, QOpenGLContext, QSurfaceFormat
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    ctx = QOpenGLContext(); ctx.create()
    s = QOffscreenSurface(); s.setFormat(ctx.format()); s.create(); ctx.makeCurrent(s)
    f = ctx.functions()
    p("  vendor:", f.glGetString(0x1F00), "| renderer:", f.glGetString(0x1F01))
except Exception as e:
    p("   (could not ask:", e, ")")
suffix = sys.argv[1] if len(sys.argv) > 1 else ""
path = os.path.join(os.path.dirname(os.path.abspath(__file__)), f"diag_gpu_out{suffix}.txt")
with open(path, "w", encoding="utf-8") as fh:
    fh.write("\n".join(out) + "\n")
print("\n".join(out))
print("\nWritten to", path)
