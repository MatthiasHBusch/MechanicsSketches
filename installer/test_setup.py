"""Tests a built Setup the way a user meets it: silent installation into a folder of its own, the editor started from
the installation (offscreen smoke tests, a real window, Windows' own file dialogs), an installation over it (upgrade),
the refusal of a foreign folder, and the silent removal. Standard library only; Windows:

    python installer/test_setup.py <work>/dist/MechanicsSketches-Setup-<version>.exe --work-dir <work>

Everything happens under <work>/test-setup (the installation in test-setup/install, logs and PDFs next to it). The
Setup runs with /VERYSILENT /SUPPRESSMSGBOXES /NOICONS and without its tasks (no desktop icon, no .msketch file
type), so it creates no shortcut and no file association; it still writes its uninstall entry (HKCU) until the
removal. The installed Python runs with -I, a PATH of Windows' own folders only (no TeX, no typst, no other Python)
and MECHANICSSKETCHES_HOME in the test folder, so the user's profile is not touched. The window check needs a
desktop session: it starts runtime\\pythonw.exe -I -m MechanicsSketches.app (as the shortcut does), waits for a
visible top-level window of that process, lists the DLLs it loaded, and then ends that process (by its PID) only; a
second run with QT_QPA_PLATFORM=windows tells a package that selects the offscreen platform from a broken Qt. The
dialog checks (native_dialogs.py) open Save, Open and Export for about a minute in all.
Exit code 0 when every check passes (--no-gui: without the window and dialog checks).

The AppId is fixed, so Windows knows one installation per user: this test would take over the uninstall entry of a real
installation of the same user and delete it at the end. It therefore refuses to run (exit code 1, before it starts any
Setup or uninstaller) while there is an installation in another folder than its own - the one the entry names, or one
in the default folder (recognised by its marker file, also when its entry is lost already);
--allow-replacing-installation overrides.
"""
import argparse
import ctypes
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
import winreg
from ctypes import wintypes

import native_dialogs

APP_ID = "413DF04E-C428-4EB4-8807-2482EBD0565C"
MARKER = "mechanicssketches-installation.txt"            # Marker in mechanicssketches.iss, holds the AppId
UNINSTALL_KEY = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{{{APP_ID}}}_is1"
SKETCH = """\
import sys
import MechanicsSketches as ms
s = ms.create_sketch("installed")
ms.add_beam(s, 0, 0, 300, 0, scale_factor=30)
ms.add_pinned_support(s, 0, 0, scale_factor=30)
ms.add_roller_support(s, 300, 0, scale_factor=30)
ms.add_force(s, 150, 0, angle_deg=90, scale_factor=30, annotation=r"$F$")
ms.save_sketch(s, sys.argv[1])
"""
results = []


def check(name: str, ok: bool, evidence: str) -> bool:
    results.append((name, "PASS" if ok else "FAIL", evidence))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {evidence}", flush=True)
    return ok


def clean_env(base: pathlib.Path) -> dict:
    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("PYTHON", "PIP_", "VIRTUAL_ENV", "CONDA", "QT_", "QT5", "MPL", "MECHANICS"))}
    env["PATH"] = os.pathsep.join([rf"{sysroot}\System32", sysroot, rf"{sysroot}\System32\Wbem"])
    env["MPLCONFIGDIR"] = str(base / "matplotlib")
    env["MECHANICSSKETCHES_HOME"] = str(base / "home")
    return env


def uninstall_entry() -> str | None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as k:
            return winreg.QueryValueEx(k, "UninstallString")[0]
    except OSError:
        return None


def registered_folder() -> str | None:
    """The folder that the uninstall entry of this user names (or the entry itself when it names none); None without
    an entry."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as k:
            values = {winreg.EnumValue(k, i)[0]: winreg.EnumValue(k, i)[1] for i in range(winreg.QueryInfoKey(k)[1])}
    except FileNotFoundError:
        return None
    folder = str(values.get("Inno Setup: App Path") or values.get("InstallLocation") or "").strip('"')
    return folder or f"an unknown folder (UninstallString {values.get('UninstallString')})"


def other_installation(app: pathlib.Path) -> str | None:
    """The folder of an installation with this AppId that is not app: the registered one, or one in the default folder
    (DefaultDirName in mechanicssketches.iss)."""
    registered = registered_folder()
    if registered and pathlib.Path(registered).resolve() != app.resolve():
        return registered
    default = pathlib.Path(os.environ["LOCALAPPDATA"]) / "Programs" / "MechanicsSketches"
    try:
        ours = APP_ID in (default / MARKER).read_text(encoding="utf-8", errors="replace")
    except OSError:
        ours = False
    return str(default) if ours and default.resolve() != app.resolve() else None


def refuse_other_installation(app: pathlib.Path, allowed: bool) -> None:
    """Before anything runs: a leftover test installation's uninstaller would delete the shared entry, too."""
    other = other_installation(app)
    if other and not allowed:
        raise SystemExit(f"MechanicsSketches is installed for this user in {other}.\nThe Setup has one fixed AppId: this "
                         f"test, which installs into {app}, would take over the uninstall entry of that installation "
                         "and delete it at the end. Nothing was run. Use another Windows account or machine, or "
                         "uninstall MechanicsSketches first. (--allow-replacing-installation runs the test anyway; "
                         "install MechanicsSketches again afterwards.)")
    if other:
        print(f"WARNING: taking over the uninstall entry of the installation in {other}", flush=True)


def run_setup(setup: pathlib.Path, target: pathlib.Path, log: pathlib.Path) -> int:
    cmd = [str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOICONS",
           "/MERGETASKS=!desktopicon,!fileassoc", f"/DIR={target}", f"/LOG={log}"]
    return subprocess.run(cmd, timeout=900).returncode


def log_errors(log: pathlib.Path) -> list:
    """Lines of an Inno Setup log that report an error. File names (error.py, pyerrors.h) do not count, nor the
    uninstaller's 'Failed to delete directory (145). Will retry later.' when it removed everything in the end."""
    if not log.exists():
        return [f"{log.name} missing"]
    text = log.read_text(encoding="utf-8", errors="replace")
    lines = [x for x in text.splitlines()
             if re.search(r"\b(error|exception|failed|fatal)\b", x, re.I) and "filename:" not in x]
    if "Removed all? Yes" in text:
        lines = [x for x in lines if "Will retry later" not in x]
    return lines


def python_checks(app: pathlib.Path, base: pathlib.Path, label: str) -> None:
    env = clean_env(base)
    py = app / "runtime" / "python.exe"
    r = subprocess.run([str(py), "-I", "-c", "import MechanicsSketches, mcp, PySide6.QtSvg, matplotlib; "
                        "print(MechanicsSketches.__file__, MechanicsSketches.__version__)"],
                       env=env, cwd=base, capture_output=True, text=True, timeout=300)
    where = r.stdout.strip().rsplit(" ", 1)[0] if r.returncode == 0 else ""
    inside = bool(where) and pathlib.Path(where).resolve().is_relative_to(app.resolve())
    check(f"{label}: imports from the installation", r.returncode == 0 and inside,
          f"exit {r.returncode}; {r.stdout.strip() or r.stderr.strip()[-300:]}")
    (base / "make_sketch.py").write_text(SKETCH, encoding="utf-8")
    sketch = base / "test.msketch"
    subprocess.run([str(py), "-I", str(base / "make_sketch.py"), str(sketch)], env=env, cwd=base, check=True,
                   timeout=300)
    for args, pdf in (([], base / f"{label}-empty.pdf"), ([sketch], base / f"{label}-sketch.pdf")):
        if pdf.exists():
            pdf.unlink()
        r = subprocess.run([str(py), "-I", "-m", "MechanicsSketches.app", *map(str, args), "--smoke-test", str(pdf)],
                           env=env, cwd=base, capture_output=True, text=True, timeout=300)
        ok = r.returncode == 0 and pdf.exists() and pdf.read_bytes()[:5] == b"%PDF-" and pdf.stat().st_size > 500
        check(f"{label}: --smoke-test {'with ' + sketch.name if args else 'without a file'}", ok,
              f"exit {r.returncode}, {pdf.name} {pdf.stat().st_size if pdf.exists() else 'missing'} bytes"
              + ("" if ok else f"; {r.stderr.strip()[-500:]}"))


def visible_windows(pid: int) -> list:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd) and not user32.GetWindow(hwnd, 4):  # GW_OWNER
            buf = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, buf, 512)
            found.append(buf.value)
        return True
    user32.EnumWindows(callback, 0)
    return found


def gui_check(app: pathlib.Path, base: pathlib.Path, label: str, platform: str | None = None) -> None:
    """The editor as the shortcut starts it shows a window. platform: QT_QPA_PLATFORM for the process (diagnosis:
    "windows" shows whether the installed Qt can open a window at all, whatever the package selects at import)."""
    env = clean_env(base)
    if platform:
        env["QT_QPA_PLATFORM"] = platform
        label += f" with QT_QPA_PLATFORM={platform} (diagnosis)"
    proc = subprocess.Popen([str(app / "runtime" / "pythonw.exe"), "-I", "-m", "MechanicsSketches.app"],
                            env=env, cwd=base)
    titles, alive = [], False
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and not titles:
            time.sleep(1)
            if proc.poll() is not None:
                break
            titles = [t for t in visible_windows(proc.pid) if t]
        time.sleep(2)                                    # still running a moment after the window appeared?
        alive = proc.poll() is None
        ps = subprocess.run(["powershell", "-NoProfile", "-Command",
                             f"$p = Get-Process -Id {proc.pid} -ErrorAction SilentlyContinue; "
                             "'TITLE:' + $p.MainWindowTitle; $p.Modules | ForEach-Object { 'MODULE:' + $_.FileName }"],
                            capture_output=True, text=True, timeout=60).stdout.splitlines()
    finally:
        if proc.poll() is None:
            proc.kill()                                  # TerminateProcess of exactly this PID
            proc.wait(timeout=30)
    title = next((x[6:] for x in ps if x.startswith("TITLE:")), "")
    modules = [x[7:] for x in ps if x.startswith("MODULE:")]
    sysroot = pathlib.Path(os.environ.get("SystemRoot", r"C:\Windows")).resolve()
    vc = re.compile(r"^(msvcp140|vcruntime140|concrt140)", re.I)
    foreign = [m for m in modules if not pathlib.Path(m).resolve().is_relative_to(app.resolve())
               and (not pathlib.Path(m).resolve().is_relative_to(sysroot) or vc.match(pathlib.Path(m).name))]
    check(f"{label}: editor window (pythonw, not offscreen)", alive and bool(titles),
          f"PID {proc.pid} alive={alive}, visible top-level windows {titles}, Get-Process MainWindowTitle {title!r}; "
          f"ended by PID")
    if alive and titles:
        check(f"{label}: the window's process loads DLLs only from the installation and Windows", not foreign,
              f"{len(modules)} modules; from elsewhere: {foreign[:5] or 'none'}")


def dialog_checks(app: pathlib.Path, base: pathlib.Path, label: str) -> None:
    """Windows' own file dialogs in the installed editor, and the Visual C++ runtime they depend on."""
    ok, evidence = native_dialogs.mutex_check(app / "runtime", base, clean_env(base))
    check(f"{label}: Visual C++ runtime for components of a current toolset", ok, evidence)
    for action in native_dialogs.ACTIONS:
        ok, evidence = native_dialogs.dialog_check(app / "runtime", base, clean_env(base), action)
        check(f"{label}: native file dialog ({action})", ok, evidence)


def remove(app: pathlib.Path, log: pathlib.Path) -> None:
    unins = app / "unins000.exe"
    if not unins.exists():
        check("uninstall", False, f"{unins} missing")
        return
    r = subprocess.run([str(unins), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/LOG={log}"], timeout=600)
    deadline = time.monotonic() + 180                    # the uninstaller finishes in a copy of itself
    while time.monotonic() < deadline and app.exists():
        time.sleep(1)
    check("uninstall: folder removed", r.returncode == 0 and not app.exists(),
          f"exit {r.returncode}; {app} {'still exists: ' + str(sorted(os.listdir(app))) if app.exists() else 'gone'}")
    check("uninstall: entry in HKCU removed", uninstall_entry() is None, f"{UNINSTALL_KEY}: {uninstall_entry()}")
    errors = log_errors(log)
    check("uninstall log without errors", not errors, f"{log.name}: {errors[:5] or 'no error lines'}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("setup", type=pathlib.Path)
    ap.add_argument("--work-dir", type=pathlib.Path, required=True)
    ap.add_argument("--no-gui", action="store_true", help="skip the window and dialog checks (no desktop session)")
    ap.add_argument("--allow-replacing-installation", action="store_true",
                    help="run although MechanicsSketches is installed for this user; its uninstall entry is LOST")
    args = ap.parse_args(argv)
    setup = args.setup.resolve()
    base = (args.work_dir / "test-setup").resolve()
    app = base / "install"
    refuse_other_installation(app, args.allow_replacing_installation)
    if app.exists():
        if (app / "unins000.exe").exists():
            print(f"Removing an earlier test installation in {app}")
            subprocess.run([str(app / "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], timeout=600)
            for _ in range(180):
                if not app.exists():
                    break
                time.sleep(1)
        if app.exists():
            raise SystemExit(f"{app} exists and is not a removable test installation: delete it first.")
    if base.exists():
        shutil.rmtree(base)
    base.mkdir(parents=True)
    print(f"Setup {setup.name} ({setup.stat().st_size:,} bytes); test folder {base}", flush=True)

    t0 = time.monotonic()
    code = run_setup(setup, app, base / "install.log")
    took = time.monotonic() - t0
    files = [f for f in app.rglob("*") if f.is_file()] if app.exists() else []
    installed = check("install (silent, no tasks)", code == 0 and (app / "runtime" / "pythonw.exe").exists(),
                      f"exit {code} in {took:.0f} s; {len(files):,} files, "
                      f"{sum(f.stat().st_size for f in files) / 1e6:,.0f} MB")
    check("install log without errors", not log_errors(base / "install.log"),
          f"{log_errors(base / 'install.log')[:5] or 'no error lines'}")
    if not installed:
        tail = (base / "install.log").read_text(encoding="utf-8", errors="replace").splitlines()[-12:]
        raise SystemExit("The installation failed; the end of install.log:\n  " + "\n  ".join(tail))
    check("uninstall entry in HKCU", uninstall_entry() is not None, f"UninstallString {uninstall_entry()}")
    python_checks(app, base, "installed")
    if not args.no_gui:
        gui_check(app, base, "installed")
        gui_check(app, base, "installed", platform="windows")
        dialog_checks(app, base, "installed")

    (app / "user-file.txt").write_text("a file the user put next to the program", encoding="utf-8")
    code = run_setup(setup, app, base / "upgrade.log")
    check("install over the existing installation (upgrade)", code == 0 and (app / "user-file.txt").exists(),
          f"exit {code}; the user's file next to the program {'kept' if (app / 'user-file.txt').exists() else 'LOST'}")
    check("upgrade log without errors", not log_errors(base / "upgrade.log"),
          f"{log_errors(base / 'upgrade.log')[:5] or 'no error lines'}")
    python_checks(app, base, "upgraded")
    (app / "user-file.txt").unlink()

    foreign = base / "foreign"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("not ours", encoding="utf-8")
    code = run_setup(setup, foreign, base / "foreign.log")
    check("refuses a non-empty foreign folder", code != 0 and sorted(os.listdir(foreign)) == ["keep.txt"],
          f"exit {code}; folder holds {sorted(os.listdir(foreign))}")

    remove(app, base / "uninstall.log")

    print("\nVerification matrix")
    for name, status, evidence in results:
        print(f"  {status}  {name}\n        {evidence}")
    failed = [r for r in results if r[1] != "PASS"]
    print(f"\n{len(results) - len(failed)} of {len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
