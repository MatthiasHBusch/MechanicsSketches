"""Checks what no offscreen test reaches: the staged or installed editor with Windows' own file dialogs open, and the
Visual C++ runtime the process ends up with. Used by build_installer.py (stage) and test_setup.py (installation), and
on its own against any runtime folder (it runs no Setup and changes nothing there):

    python installer/native_dialogs.py <folder>\\runtime --work-dir <work>

Why: a native file dialog loads the shell extensions of the machine (icon overlays of Nextcloud, OneDrive, ...) into
the editor's process. An extension that asks for msvcp140.dll gets the copy the process has loaded already, whichever
folder it came from. With the copy of 2020 that PyQt5-Qt5 5.15.2 brought (14.26), an extension built with Visual Studio
2022 17.10 or later dies in its first std::mutex lock (access violation reading address 0 in msvcp140.dll), and the
editor with it, seconds after the dialog opened. Microsoft's rule: the runtime must be at least as new as the newest
toolset used by any component of the process.

- mutex_check: locks a std::mutex as such a component lays it out, through the msvcp140.dll of the process. Needs no
  shell extension and no display, so it finds an old runtime on every machine.
- dialog_check: starts the editor as the shortcut does (pythonw -I, app.main) in the user's session, opens a dialog
  through the editor's own menu action, keeps it open, changes the folder once, closes it as Cancel would, and expects
  the editor to end normally. It needs a desktop session. What it can find depends on the machine's extensions, so the
  evidence names those that were loaded.

Standard library only, Windows only.
"""
import argparse
import ctypes
import os
import pathlib
import re
import subprocess
import sys
import time
from ctypes import wintypes

# the runtime DLLs under the names every program asks for (a name with a hash, as in numpy.libs, is private to a package)
RUNTIME_NAME = re.compile(r"^(msvcp140|vcruntime140|concrt140|vccorlib140|vcomp140)(_\w+)?\.dll$", re.I)
ACTIONS = ("save_as", "open_dialog", "export_dialog")        # methods of the editor's MainWindow
SECONDS = {"save_as": 25.0, "open_dialog": 10.0, "export_dialog": 10.0}
WM_SETTEXT, WM_CLOSE, WM_COMMAND, IDOK = 0x000C, 0x0010, 0x0111, 1

# the editor as the shortcut starts it; one menu action by itself once the window is up, then the window closes
PROBE = """\
import sys
action = sys.argv[1]
import MechanicsSketches.app as app
from MechanicsSketches.gui.qt import QTimer
from MechanicsSketches.gui.mainwindow import MainWindow
show = MainWindow.show
def show_and_act(self):
    show(self)
    def act():
        getattr(self, action)()
        self.close()
    QTimer.singleShot(1000, act)
MainWindow.show = show_and_act
sys.exit(app.main([]))
"""

# std::mutex as code built with VS 2022 17.10 or later creates it: a constant (type _Mtx_try, zeros, owner -1, count 0)
MUTEX_PROBE = """\
import ctypes
import MechanicsSketches.gui.qt
class Mutex(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("critical_section", ctypes.c_ulonglong * 8), ("thread_id", ctypes.c_long),
                ("count", ctypes.c_int)]
crt = ctypes.WinDLL("msvcp140.dll")
crt._Mtx_lock.argtypes = crt._Mtx_unlock.argtypes = [ctypes.c_void_p]
k32 = ctypes.WinDLL("kernel32")
k32.GetModuleFileNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint]
name = ctypes.create_unicode_buffer(1024)
k32.GetModuleFileNameW(crt._handle, name, 1024)
print(name.value, flush=True)
m = Mutex(2, (0,) * 8, -1, 0)
locked = crt._Mtx_lock(ctypes.byref(m)) == 0 and m.count == 1
raise SystemExit(0 if locked and crt._Mtx_unlock(ctypes.byref(m)) == 0 and m.count == 0 else 3)
"""


class ModuleEntry(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("th32ModuleID", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("GlblcntUsage", wintypes.DWORD), ("ProccntUsage", wintypes.DWORD), ("modBaseAddr", ctypes.c_void_p),
                ("modBaseSize", wintypes.DWORD), ("hModule", wintypes.HMODULE), ("szModule", wintypes.WCHAR * 256),
                ("szExePath", wintypes.WCHAR * 260)]


def loaded_modules(pid: int) -> list:
    """Paths of the DLLs a process has loaded; empty when it is gone or just loading (try again)."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.Module32FirstW.argtypes = k32.Module32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ModuleEntry)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot = k32.CreateToolhelp32Snapshot(0x8, pid)                    # TH32CS_SNAPMODULE
    if not snapshot or snapshot == wintypes.HANDLE(-1).value:
        return []
    entry = ModuleEntry(dwSize=ctypes.sizeof(ModuleEntry))
    out = []
    more = k32.Module32FirstW(snapshot, ctypes.byref(entry))
    while more:
        out.append(entry.szExePath)
        more = k32.Module32NextW(snapshot, ctypes.byref(entry))
    k32.CloseHandle(snapshot)
    return out


def _user32():
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPCWSTR, wintypes.UINT,
                                      wintypes.UINT, ctypes.c_void_p]
    return u


ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def _text(u, hwnd, of) -> str:
    buf = ctypes.create_unicode_buffer(1024)
    of(hwnd, buf, 1024)
    return buf.value


def child_windows(hwnd) -> list:
    """(handle, class, control id, text) of every visible window inside hwnd."""
    u, out = _user32(), []

    @ENUM
    def callback(h, _):
        if u.IsWindowVisible(h):
            out.append((h, _text(u, h, u.GetClassNameW), u.GetDlgCtrlID(h), _text(u, h, u.GetWindowTextW)))
        return True
    u.EnumChildWindows(hwnd, callback, 0)
    return out


def file_dialog(pid: int):
    """(handle, title) of the process's native file dialog (a dialog that holds a shell folder view), or None."""
    u, out = _user32(), []

    @ENUM
    def callback(h, _):
        owner = wintypes.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(owner))
        if owner.value == pid and u.IsWindowVisible(h) and _text(u, h, u.GetClassNameW) == "#32770":
            out.append((h, _text(u, h, u.GetWindowTextW)))
        return True
    u.EnumWindows(callback, 0)
    return next((d for d in out if any(c[1] == "DUIViewWndClassName" for c in child_windows(d[0]))), None)


def change_folder(hwnd, folder: str) -> bool:
    """Types folder into the dialog's file name field and presses its default button: the dialog goes there."""
    u = _user32()
    fields = [c[0] for c in child_windows(hwnd) if c[1] == "Edit" and c[2] in (1001, 1148)]     # save, open
    if not fields:
        return False
    done = ctypes.c_size_t()
    u.SendMessageTimeoutW(fields[0], WM_SETTEXT, 0, folder, 0x2, 5000, ctypes.byref(done))      # SMTO_ABORTIFHUNG
    return bool(u.PostMessageW(hwnd, WM_COMMAND, IDOK, 0))


def shows_folder(hwnd, folder: str) -> bool:
    """The address bar of the dialog names the folder."""
    return any(c[1] == "ToolbarWindow32" and c[3].lower().endswith(folder.lower().rstrip("\\"))
               for c in child_windows(hwnd))


def runtime_origin(modules: list, runtime: pathlib.Path) -> tuple:
    """(names of the loaded Visual C++ runtime DLLs that came from the folder of python.exe, paths of the others)."""
    loaded = sorted({pathlib.Path(m) for m in modules if RUNTIME_NAME.match(pathlib.Path(m).name)})
    own = [m for m in loaded if m.resolve().parent == runtime.resolve()]
    return sorted({m.name.lower() for m in own}), [str(m) for m in loaded if m not in own]


def third_party(modules: list, runtime: pathlib.Path) -> list:
    """Loaded DLLs that belong neither to the installation nor to Windows: the machine's shell extensions."""
    windows = pathlib.Path(os.environ.get("SystemRoot", r"C:\Windows")).resolve()
    return [m for m in modules if not any(pathlib.Path(m).resolve().is_relative_to(d)
                                          for d in (runtime.resolve(), windows))]


def dialog_check(runtime: pathlib.Path, work: pathlib.Path, env: dict, action: str, seconds: float | None = None) -> tuple:
    """(passed, evidence) of one dialog; see the module docstring. Ends the process it started in every case."""
    seconds = seconds or SECONDS[action]
    work.mkdir(parents=True, exist_ok=True)
    probe = work / "dialog_probe.py"
    probe.write_text(PROBE, encoding="utf-8")
    env = {k: v for k, v in env.items() if not k.upper().startswith("QT_")}
    folder = os.environ.get("SystemRoot", r"C:\Windows")
    proc = subprocess.Popen([str(runtime / "pythonw.exe"), "-I", str(probe), action], env=env, cwd=work)
    modules, dialog, asked, moved = [], None, False, False
    try:
        start = time.monotonic()
        while proc.poll() is None and dialog is None and time.monotonic() - start < 60:
            time.sleep(0.2)
            dialog = file_dialog(proc.pid)
        if dialog is None:
            return False, (f"{action}: no native file dialog within {time.monotonic() - start:.0f} s "
                           f"({'the process still ran' if proc.poll() is None else f'exit code {proc.returncode:#x}'}; "
                           "the check needs a desktop session)")
        opened = time.monotonic()
        while proc.poll() is None and time.monotonic() - opened < seconds:
            time.sleep(0.25)
            modules = loaded_modules(proc.pid) or modules
            if not asked and time.monotonic() - opened > seconds / 2:
                asked = change_folder(dialog[0], folder)
            moved = moved or (asked and shows_folder(dialog[0], folder))
        lasted = time.monotonic() - opened
        extensions = ", ".join(sorted({pathlib.Path(m).name for m in third_party(modules, runtime)})) or "none"
        if proc.poll() is not None:
            return False, (f"{action}: the editor DIED {lasted:.1f} s after the dialog {dialog[1]!r} opened, exit code "
                           f"{proc.returncode & 0xFFFFFFFF:#010x}; DLLs of other programs in the process: {extensions}")
        _user32().PostMessageW(dialog[0], WM_CLOSE, 0, 0)
        try:
            code = proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            return False, f"{action}: the editor did not end within 30 s after the dialog was closed"
    finally:
        if proc.poll() is None:
            proc.kill()                                          # TerminateProcess of exactly this PID
            proc.wait(timeout=30)
    own, others = runtime_origin(modules, runtime)
    # a component may bring a runtime DLL whose name the installation does not have; it must not replace one it has
    wrong = [m for m in others if (runtime / pathlib.Path(m).name).exists()] or "msvcp140.dll" not in own
    ok = code == 0 and not wrong and moved
    return ok, (f"{action}: dialog {dialog[1]!r} open for {lasted:.0f} s, {'went to' if moved else 'did NOT go to'} "
                f"{folder}, exit code {code & 0xFFFFFFFF:#x}; Visual C++ runtime from the folder of python.exe: "
                f"{', '.join(own) or 'none'}, from elsewhere: {', '.join(others) or 'none'}; DLLs of other programs in "
                f"the process: {extensions}")


def mutex_check(runtime: pathlib.Path, work: pathlib.Path, env: dict) -> tuple:
    """(passed, evidence): the msvcp140.dll of a process that uses Qt locks a std::mutex of a current toolset."""
    work.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([str(runtime / "python.exe"), "-I", "-c", MUTEX_PROBE], env=env, cwd=work, capture_output=True,
                       text=True, timeout=120)
    where = r.stdout.strip() or "(msvcp140.dll not found)"
    if r.returncode == 0:
        return True, f"{where} locks a std::mutex of a current toolset"
    return False, (f"{where} cannot lock a std::mutex of a current toolset (Visual Studio 2022 17.10 or later): exit code "
                   f"{r.returncode & 0xFFFFFFFF:#x}, {(r.stderr.strip().splitlines() or ['no message'])[-1]}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Native file dialogs and the Visual C++ runtime of a runtime folder "
                                             "(see the docstring).")
    ap.add_argument("runtime", type=pathlib.Path, help="the folder with pythonw.exe")
    ap.add_argument("--work-dir", type=pathlib.Path, required=True, help="folder for the probe and the editor's data")
    ap.add_argument("--action", choices=ACTIONS, action="append", help="only this dialog (repeatable)")
    ap.add_argument("--seconds", type=float, help="how long each dialog stays open")
    args = ap.parse_args(argv)
    work = args.work_dir.resolve() / "native-dialogs"
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("PYTHON", "VIRTUAL_ENV", "CONDA", "QT", "MPL", "MECHANICSSKETCHES"))}
    env.update(MECHANICSSKETCHES_HOME=str(work / "home"), MPLCONFIGDIR=str(work / "matplotlib"))
    runtime = args.runtime.resolve()
    results = [mutex_check(runtime, work, env)]
    print(f"[{'PASS' if results[0][0] else 'FAIL'}] {results[0][1]}", flush=True)
    for action in args.action or ACTIONS:
        results.append(dialog_check(runtime, work, env, action, args.seconds))
        print(f"[{'PASS' if results[-1][0] else 'FAIL'}] {results[-1][1]}", flush=True)
    return 0 if all(ok for ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
