"""Build the Windows installer of MechanicsSketches: one Setup.exe that holds Python, PySide6, matplotlib, the MCP SDK
and the package, for people without Python. Standard library only; runs with any Python 3.11.4 or later on 64-bit
Windows, from the root of a checkout:

    python installer/build_installer.py --work-dir D:\\ms-build
        # -> D:\\ms-build\\dist\\MechanicsSketches-Setup-<version>.exe, SHA256SUMS.txt, sources\\

Needs Inno Setup 6 (ISCC.exe: --iscc, the environment variable ISCC, the PATH or the usual install folders), git (to
name the commit) and the internet (the Python runtime from GitHub, the packages from PyPI).

Work folder: --work-dir, else the environment variable MECHANICSSKETCHES_BUILD_DIR, else build/installer in the
checkout (git-ignored). It holds the downloads (reused by the next run), the stage, the build environment and dist/
with the Setup, SHA256SUMS.txt and sources/ (without --work-dir, dist/ is the checkout's dist/). The build refuses a
work folder inside a folder that a Nextcloud/ownCloud client synchronises (it would upload about 1 GB) unless
--allow-synced-work-dir is given. It refuses a working tree with uncommitted changes (git status --porcelain)
unless --allow-dirty is given; BUILD_INFO.txt in the installation names the commit, or says it had changes.

Steps:
 1. Python: the relocatable CPython of python-build-standalone pinned in PYTHON, checked against the SHA-256 that
    the release publishes, unpacked into <work>/stage/runtime.
 2. The MechanicsSketches wheel, built from this checkout in a separate build environment (<work>/buildenv, a venv
    of the staged Python) whose tools (hatchling and what it needs) come from installer/build-requirements.lock,
    every file checked by its SHA-256. The wheel must hold only the package (check_wheel).
 3. The packages: installer/requirements.lock (every dependency of MechanicsSketches[all] with its version and the
    SHA-256 of its Windows wheel), installed with --require-hashes --no-deps; then the wheel with --no-deps; then
    `pip check`.
 4. Clean-up: no console-script shims (Scripts/ embeds the build machine's interpreter path; the shortcuts start
    everything with `pythonw -I -m ...`), no direct_url.json, no debug symbols; what TRIM and QT_KEEP leave out
    (unused Qt modules, among them all that are GPL only, Qt's tools, QML and translations, the OpenGL fallback, the
    Visual C++ runtimes in PySide6 and shiboken6, test suites), also in the RECORD files; one current Visual C++
    runtime next to python.exe, from the package of Microsoft pinned in VC_RUNTIME_SOURCE; a check that every import
    of every remaining binary resolves and that the RECORD files are true; every module compiled ahead (unchecked-hash
    .pyc with relative file names); every staged file is searched for this machine's build and home paths.
 5. Check: the Visual C++ runtime files of the stage follow the rules of vc_runtime_problems and serve components
    built with a current toolset (native_dialogs.mutex_check), both always fatal;
    the staged interpreter imports CHECK_IMPORTS (and MCP_SERVER when it exists); the shortcut's editor could
    open a window (no QApplication on Qt's offscreen platform before main()); the editor runs its own --smoke-test
    (offscreen, exports a sketch to PDF, then an empty one) with a PATH that has neither TeX nor typst; every DLL the
    process loads comes from the installation or from Windows; the LaTeX labels of a sketch are typeset without TeX;
    the editor survives Windows' own file dialogs (native_dialogs.dialog_check: they open on the screen for about a
    minute). A missing MCP_SERVER, a window that would be offscreen, labels that are not typeset and a dialog that
    fails (or cannot open: no desktop session) are warnings (listed again at the end), and failures with --release.
 6. Licences: THIRD_PARTY_LICENSES.txt from Python's licence file, the curated texts of installer/third_party_native.txt
    and the metadata and licence files of every installed distribution. Every .dll of the stage must match
    NATIVE_COVERAGE, else the build stops. THIRD_PARTY_NOTICES.txt (installer/THIRD_PARTY_NOTICES.txt filled in): the
    licences of the parts (Qt and PySide6: LGPL v3) and where the source code is; the wizard shows
    it with the MIT licence before the installation. Also LICENSE.txt, BUILD_INFO.txt, the icon and the marker file
    mechanicssketches-installation.txt (with the AppId; the installer recognises its own folders by it).
 7. ISCC compiles installer/mechanicssketches.iss with the version of the package; the source archives named in
    installer/sources.lock (Qt, PySide6 and shiboken6, about 74 MB) are downloaded into dist/sources, to be published
    next to the Setup; dist/SHA256SUMS.txt lists the Setup and those archives.

Options: --stage-only (steps 1-6), --skip-stage (only step 7, on an existing stage), --allow-dirty (see above),
--lock (write the lock files anew and stop, see below), --require-mcp-server (a missing MCP server stops the build),
--release (every warning of step 5 stops the build; implies --require-mcp-server; refuses --allow-dirty).
installer/test_setup.py then tests the built Setup (installation, editor, upgrade, removal).

Updating:
- A new Python runtime: a new PYTHON entry (URL and the SHA-256 from the release's SHA256SUMS file).
- The Visual C++ runtime, before every release: a new VC_RUNTIME_SOURCE entry (how: see there). It must be at least as
  new as whatever the shell extensions of the users' machines were built with, so take the newest released one.
- New package versions: change installer/constraints.txt (the versions of a tested environment, pip freeze without
  test and build tools) or installer/build-constraints.txt (hatchling and its dependencies), then
      python installer/build_installer.py --lock --allow-dirty
  which resolves them with the staged Python (binary wheels only) and writes installer/requirements.lock,
  installer/build-requirements.lock with the SHA-256 that PyPI publishes for each file. sources.lock (the source of
  Qt and PySide6) is kept by hand: its archives are on download.qt.io, not on PyPI. After a new PySide6 it and the
  licence texts of the code inside Qt must follow (installer/qt_attributions.py; README.md, Locks and updates); the
  build warns until they do (qt_problems).
  Review the difference, check NATIVE_COVERAGE and installer/third_party_native.txt against what the new wheels
  bundle (the build stops on any .dll it does not know), and commit.
The installer is not signed: Windows SmartScreen warns for every newly downloaded copy (installer/README.md).
"""
import argparse
import base64
import csv
import email.parser
import hashlib
import json
import os
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile

import native_dialogs

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
ISS = HERE / "mechanicssketches.iss"
ICON = HERE / "mechanicssketches.ico"
CONSTRAINTS = HERE / "constraints.txt"
BUILD_CONSTRAINTS = HERE / "build-constraints.txt"
LOCK = HERE / "requirements.lock"
BUILD_LOCK = HERE / "build-requirements.lock"
SOURCES_LOCK = HERE / "sources.lock"
NATIVE = HERE / "third_party_native.txt"
# the archives that sources.lock must name: the source of every shipped file of Qt, PySide6 and shiboken6
# (qt_attributions.py, SHIPPED, says which file comes from which)
QT_SOURCES = ("pyside-setup", "qtbase", "qtimageformats", "qtsvg")
NOTICES = HERE / "THIRD_PARTY_NOTICES.txt"
LGPL = HERE / "LGPL-3.0.txt"                             # with the GPL v3, which it supplements
APP = "MechanicsSketches"
APP_ID = "413DF04E-C428-4EB4-8807-2482EBD0565C"          # AppIdPlain in mechanicssketches.iss
MARKER = "mechanicssketches-installation.txt"            # Marker in mechanicssketches.iss
ENV_WORK = "MECHANICSSKETCHES_BUILD_DIR"
REPO_URL = "https://github.com/MatthiasHBusch/MechanicsSketches"

# python-build-standalone (github.com/astral-sh/python-build-standalone), release 20261211, CPython 3.13.18; the
# SHA-256 is the release's own (its SHA256SUMS file), not one computed from a download
PYTHON = {
    "url": "https://github.com/astral-sh/python-build-standalone/releases/download/20261211/"
           "cpython-3.13.18%2B20261211-x86_64-pc-windows-msvc-install_only.tar.gz",
    "file": "cpython-3.13.18+20261211-x86_64-pc-windows-msvc-install_only.tar.gz",
    "sha256": "b2beeb6595d743546592a04c476f80b0f840073c04f281993b07499f7c80fa9e",
    "version": "3.13.18",
    "release": "20261211",
}

# The Visual C++ runtime of the installation: one set of files of one version, next to python.exe, where the loader
# looks first. It replaces the vcruntime140 files that Python brings and the sets in PySide6 and shiboken6 (TRIM). An
# older set (14.26, in PyQt5-Qt5) crashed the editor in every native file dialog on machines with a recently built shell
# extension (see native_dialogs.py). Microsoft's rule (learn.microsoft.com/cpp/porting/binary-compat-2015-2017): the
# runtime must be at least as new as the newest toolset used by any component of the process - here also by other
# programs' extensions.
# Source: the package with the folder VC\Redist\MSVC\<version>\x64\Microsoft.VC145.CRT of Visual Studio 2026, which
# Microsoft's list of Distributable Code names, from Microsoft's own server; the address holds the SHA-256 that the
# Visual Studio manifest states. To update: https://aka.ms/vs/18/stable/channel (JSON) names the manifest
# VisualStudio.vsman; in it take url and sha256 of the package Microsoft.VC.<version>.CRT.Redist.X64.base whose version
# is that of Microsoft.VisualCpp.Redist.14.Latest. Not a newer one: that is a preview, which may not be redistributed.
VC_RUNTIME_SOURCE = {
    "url": "https://download.visualstudio.microsoft.com/download/pr/aad09a18-fd5d-45d3-91e5-9fc87e932d9f/"
           "40d09d7e3ee369b84c7fb47cb76e773c54f2614e24d72fbcbf38a3821f67f86b/"
           "Microsoft.VC.14.52.CRT.Redist.X64.base.vsix",
    "file": "Microsoft.VC.14.52.CRT.Redist.X64.base.vsix",
    "sha256": "40d09d7e3ee369b84c7fb47cb76e773c54f2614e24d72fbcbf38a3821f67f86b",
    "folder": "Contents/VC/Redist/MSVC/14.52.37025/x64/Microsoft.VC145.CRT/",
    "version": "14.52.37029.0",
    # what the binaries of the stage import, no more: a name that is not here is found where the component that asks
    # for it brings it, or in Windows (vc_runtime_gaps tells when the stage needs another one)
    "names": ("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "vcruntime140.dll", "vcruntime140_1.dll"),
}
# no runtime file may be older, not even a private copy with a hash in its name (numpy.libs): the toolset 14.40 (Visual
# Studio 2022 17.10) is the one whose std::mutex an older msvcp140.dll cannot be trusted with (Microsoft's STL
# changelog; in tests with the same shell extension 14.26 crashed, 14.38 and later did not)
VC_MINIMUM = (14, 40)

# Imported by the staged interpreter before packing (step 5); every one must import. Once the MCP server is part of
# the checkout, add MCP_SERVER here as well (or build with --require-mcp-server).
CHECK_IMPORTS = ["MechanicsSketches", "MechanicsSketches.app", "MechanicsSketches.editor",
                 "MechanicsSketches.qt_renderer", "MechanicsSketches.renderer", "MechanicsSketches.platform_util",
                 "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "PySide6.QtSvg", "PySide6.QtSvgWidgets",
                 "PySide6.QtPrintSupport", "matplotlib", "matplotlib.pyplot", "matplotlib.backends.backend_svg", "numpy",
                 "mcp", "mcp.server.lowlevel", "mcp.server.stdio", "pydantic", "anyio"]
# the module of the entry point mechanicssketches-mcp (pyproject.toml): it must import and have main(); while it is
# not in the checkout the build warns, and with --require-mcp-server it stops
MCP_SERVER = "MechanicsSketches.mcp_server"

SP = "Lib/site-packages/"
# Qt modules the installation keeps (PySide6 module names): what the package uses (gui/qt.py). Every other PySide6 module
# goes, with the Qt libraries and plugins that only it needs. Before adding one, check its licence: some modules of the
# wheel are GPL only (https://doc.qt.io/qt-6/licensing.html lists them; QT_GPL_ONLY below).
QT_KEEP = {"QtCore", "QtGui", "QtWidgets", "QtSvg", "QtSvgWidgets", "QtPrintSupport"}
# plugin folders of PySide6/plugins that stay; a plugin in them that needs a removed Qt library goes too
QT_PLUGINS_KEEP = {"platforms", "imageformats", "iconengines", "styles"}
# name parts of the Qt libraries that The Qt Company offers under the GPL v3 but not under the LGPL v3 (the page above,
# read for 6.12; protobuf, charts and datavisualization for safety): the build stops if one is in the stage
QT_GPL_ONLY = re.compile(r"canvaspainter|coap|graphs|grpc|protobuf|httpserver|lottie|mqtt|networkauth|qmlcompiler|"
                         r"quick3d|timeline|virtualkeyboard|waylandcompositor|charts|datavisualization", re.I)
# further files and folders that are left out, relative to the runtime folder, with the reason; every entry must
# exist (a changed wheel must be looked at again)
TRIM = {
    **{SP + f"PySide6/{n}": "for developing with Qt" for n in ("doc", "glue", "include", "lib", "metatypes", "scripts",
                                                              "typesystems")},
    **{SP + f"shiboken6/{n}": "for building other bindings" for n in ("include", "lib")},
    SP + "PySide6/qml": "QML modules, for QtQml/QtQuick, which are not kept",
    SP + "PySide6/resources": "resources of QtWebEngine and the tools",
    SP + "PySide6/translations": "translations of Qt's own dialogs, loaded only through a QTranslator, which the "
                                 "package does not install",
    SP + "PySide6/opengl32sw.dll": "software OpenGL (Mesa llvmpipe), a fallback for OpenGL contexts, which the editor "
                                   "does not create",
    SP + "PySide6/plugins/platforms/qdirect2d.dll": "another way to draw on the screen, only on request",
    **{SP + f"{p}/{n}.dll": "Visual C++ runtime; VC_RUNTIME_SOURCE takes its place"
       for p in ("PySide6", "shiboken6")
       for n in ("concrt140", "msvcp140", "msvcp140_1", "msvcp140_2", "msvcp140_codecvt_ids", "vcamp140",
                 "vccorlib140", "vcomp140", "vcruntime140", "vcruntime140_1")},
    SP + "matplotlib/mpl-data/sample_data": "example data of matplotlib's gallery",
}
TRIM_DIR_NAMES = {"tests"}          # test suites inside the packages (numpy, matplotlib, ...), anywhere in site-packages

LICENCE_NAMES = re.compile(r"^(licen[cs]e|copying|notice|authors|copyright)", re.I)
VC_RUNTIME = re.compile(r"^(msvcp140|vcomp140|vcruntime140|concrt140|vccorlib140|vcamp140|mfc140)", re.I)
HASHED = re.compile(r"-[0-9a-f]{32}\.dll$", re.I)            # a private copy, named by a wheel repair tool
# imports that may stay unresolved: what needs them is never loaded by the application
KNOWN_MISSING = {"mfc140u.dll": "pythonwin (pywin32's MFC editor), which nothing here starts"}
# every .dll of the stage, by path relative to the runtime folder (lower case; "<h>" stands for the 32 hex digits a
# wheel repair tool puts into a name), with where its licence is (third_party_native.txt lists the same). A .dll that
# is not in this list stops the build: a new native library needs its licence checked first. .pyd files are the
# extension modules of a distribution and must be listed in its RECORD (their licence is the distribution's).
SPW = SP.replace("/", "\\").lower()
QT = SPW + "pyside6\\"
NATIVE_COVERAGE = {
    **{f"{n}.dll": "Python (runtime/LICENSE.txt)" for n in ("python3", "python313")},
    **{n: "Microsoft Visual C++ runtime" for n in VC_RUNTIME_SOURCE["names"]},
    **{f"dlls\\{n}.dll": "libraries compiled into Python"
       for n in ("libcrypto-3-x64", "libffi-8", "libssl-3-x64", "sqlite3", "tcl86t", "tk86t", "zlib1")},
    **{f"tcl\\{n}": "Tcl/Tk (runtime/LICENSE.txt), Tix (third_party_native.txt)"
       for n in ("dde1.4\\tcldde14.dll", "reg1.3\\tclreg13.dll", "tix8.4.3\\tix84.dll")},
    **{f"{QT}qt6{m[2:].lower()}.dll": "Qt 6 (LGPL v3) and the code it contains (third_party_native.txt)"
       for m in QT_KEEP},
    f"{QT}pyside6.abi3.dll": "PySide6 (LGPL v3)",
    f"{SPW}shiboken6\\shiboken6.abi3.dll": "shiboken6 (LGPL v3)",
    **{f"{QT}plugins\\{n}.dll": "Qt 6 plugins (LGPL v3; libjpeg-turbo, libtiff, libwebp: third_party_native.txt)"
       for n in ("iconengines\\qsvgicon", "imageformats\\qgif", "imageformats\\qicns", "imageformats\\qico",
                 "imageformats\\qjpeg", "imageformats\\qsvg", "imageformats\\qtga", "imageformats\\qtiff",
                 "imageformats\\qwbmp", "imageformats\\qwebp", "platforms\\qminimal", "platforms\\qoffscreen",
                 "platforms\\qwindows", "styles\\qmodernwindowsstyle")},
    f"{SPW}numpy.libs\\libscipy_openblas64_-<h>.dll": "OpenBLAS and the GCC runtime (numpy's LICENSE.txt)",
    f"{SPW}numpy.libs\\msvcp140-<h>.dll": "Microsoft Visual C++ runtime",
    **{f"{SPW}{n}": "pywin32's licence files"
       for n in ("isapi\\pyisapi_loader.dll", "pythonwin\\scintilla.dll", "pywin32_system32\\pythoncom313.dll",
                 "pywin32_system32\\pywintypes313.dll", "win32\\perfmondata.dll")},
}


def say(text: str) -> None:
    print(text, flush=True)


WARNINGS = []


def warn(text: str, strict: bool, flag: str) -> None:
    """A defect of the package that the installation would carry: a failure when strict (flag), else a warning that
    is repeated at the end of the build."""
    if strict:
        raise SystemExit(f"{text} ({flag}).")
    WARNINGS.append(text)
    say(f"  WARNING: {text}.")


def version() -> str:
    text = (ROOT / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.M).group(1)


def numeric(v: str) -> str:
    """PEP 440 to the four numbers Windows wants in a file version: 1.1.0 -> 1.1.0.0, 1.2.dev0 -> 1.2.0.0."""
    nums = re.match(r"\d+(?:\.\d+)*", v).group(0).split(".")[:4]
    return ".".join((nums + ["0"] * 4)[:4])


def sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def size_mb(path: pathlib.Path) -> float:
    if path.is_file():
        return path.stat().st_size / 1e6
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) / 1e6


# ---------------------------------------------------------------------------------------------- the work folder
WORK = STAGE = RUNTIME = BUILDENV = DOWNLOADS = DIST = None


def set_work_dir(given: str | None) -> None:
    global WORK, STAGE, RUNTIME, BUILDENV, DOWNLOADS, DIST
    chosen = given or os.environ.get(ENV_WORK)
    WORK = pathlib.Path(chosen).resolve() if chosen else ROOT / "build" / "installer"
    DIST = WORK / "dist" if chosen else ROOT / "dist"
    STAGE, RUNTIME = WORK / "stage", WORK / "stage" / "runtime"
    BUILDENV, DOWNLOADS = WORK / "buildenv", WORK / "downloads"


def synced_root(path: pathlib.Path) -> pathlib.Path | None:
    """The folder that a Nextcloud/ownCloud client synchronises and that contains path (its journal .sync_*.db lies
    in the root of the synchronised folder), or None."""
    for d in [path, *path.parents]:
        if d.is_dir() and (any(d.glob(".sync_*.db")) or any(d.glob("._sync_*.db"))):
            return d
    return None


def check_work_dir(allow_synced: bool) -> None:
    for d in (WORK, DIST):
        root = synced_root(d)
        if root and not allow_synced:
            raise SystemExit(f"The work folder {d} lies in {root}, which a Nextcloud/ownCloud client synchronises "
                             "(.sync_*.db): the build would upload about 1 GB. Pass --work-dir (or set "
                             f"{ENV_WORK}) to a folder outside it, or --allow-synced-work-dir.")
    say(f"Work folder: {WORK}\nOutput: {DIST}")


# ---------------------------------------------------------------------------------------------- the source
def source_state() -> dict:
    """The commit of the checkout and whether the working tree has changes (None: not a git checkout)."""
    try:
        commit = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True,
                                check=True).stdout.strip()
        status = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain"], capture_output=True, text=True,
                                check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "dirty": None, "changes": []}
    changes = [x for x in status.splitlines() if x.strip()]
    return {"commit": commit, "dirty": bool(changes), "changes": changes}


def check_source(allow_dirty: bool) -> dict:
    s = source_state()
    if s["commit"] is None and not allow_dirty:
        raise SystemExit("Not a git checkout (or git is missing): the build cannot name its source. "
                         "Pass --allow-dirty to build anyway.")
    if s["dirty"] and not allow_dirty:
        raise SystemExit("The working tree has uncommitted changes (git status --porcelain):\n  "
                         + "\n  ".join(s["changes"][:20]) + "\nCommit them, or pass --allow-dirty for a test build.")
    if s["dirty"]:
        say(f"Building from commit {s['commit'][:12]} WITH {len(s['changes'])} uncommitted change(s) (--allow-dirty)")
    elif s["commit"]:
        say(f"Building from commit {s['commit'][:12]}")
    return s


# ---------------------------------------------------------------------------------------------- 1. Python
def download(url: str, target: pathlib.Path, expected: str) -> pathlib.Path:
    """url into target, once (a later run reuses the file); the SHA-256 must be the expected one."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and sha256(target) == expected:
        say(f"  {target.name} (downloaded before, SHA-256 checked)")
        return target
    part = target.with_name(target.name + ".part")
    say(f"  downloading {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "build-installer"})
    with urllib.request.urlopen(req, timeout=120) as r, open(part, "wb") as out:
        shutil.copyfileobj(r, out, 1 << 20)
    got = sha256(part)
    if got != expected:
        part.unlink()
        raise SystemExit(f"{url}\nhas SHA-256 {got}, expected {expected}.")
    os.replace(part, target)
    say(f"  {target.stat().st_size:,} bytes, SHA-256 {got} (as expected)")
    return target


def fetch_python() -> pathlib.Path:
    say(f"Python runtime: CPython {PYTHON['version']}, python-build-standalone {PYTHON['release']}")
    return download(PYTHON["url"], DOWNLOADS / PYTHON["file"], PYTHON["sha256"])


def unpack_python(archive: pathlib.Path) -> None:
    """The archive's folder python/ becomes stage/runtime. Members that would land outside are refused."""
    for d in (STAGE, BUILDENV, WORK / "unpack"):
        if d.exists():
            shutil.rmtree(d)
    tmp = WORK / "unpack"
    tmp.mkdir(parents=True)
    with tarfile.open(archive, "r:gz") as t:
        t.extractall(tmp, filter="data")
    STAGE.mkdir(parents=True)
    os.replace(tmp / "python", RUNTIME)
    shutil.rmtree(tmp)
    if not (RUNTIME / "python.exe").exists() or not (RUNTIME / "pythonw.exe").exists():
        raise SystemExit("The runtime archive has no python.exe / pythonw.exe at the expected place.")


# ---------------------------------------------------------------------------------------------- 2./3. packages
def clean_env(minimal_path: bool = False) -> dict:
    """The environment for the staged interpreter: no PYTHON*, PIP_*, QT_*, MPL* setting of this machine, pip's cache,
    temporary files, matplotlib's cache and the package's data folder under the work folder. minimal_path: PATH
    holds only Windows' own folders (no TeX, no typst, no other Python or Qt)."""
    drop = ("PYTHON", "PIP_", "VIRTUAL_ENV", "CONDA", "QT_", "QT5", "MPL", "MECHANICSSKETCHES")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(drop)}
    tmp = WORK / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    env.update(PIP_CONFIG_FILE=os.devnull, PIP_CACHE_DIR=str(WORK / "pip-cache"), PIP_NO_INPUT="1",
               PIP_DISABLE_PIP_VERSION_CHECK="1", TMP=str(tmp), TEMP=str(tmp), MPLCONFIGDIR=str(tmp / "matplotlib"),
               MECHANICSSKETCHES_HOME=str(tmp / "home"))
    if minimal_path:
        sysroot = os.environ.get("SystemRoot", r"C:\Windows")
        env["PATH"] = os.pathsep.join([rf"{sysroot}\System32", sysroot, rf"{sysroot}\System32\Wbem"])
    return env


def run(cmd: list, **kw) -> subprocess.CompletedProcess:
    say("  > " + " ".join(str(c) for c in cmd))
    return subprocess.run([str(c) for c in cmd], check=True, env=kw.pop("env", None) or clean_env(), **kw)


def py(*args) -> list:
    """A command of the staged interpreter, isolated from this machine's Python settings (-I)."""
    return [RUNTIME / "python.exe", "-I", *args]


def bpy(*args) -> list:
    """A command of the build environment (a venv of the staged interpreter)."""
    return [BUILDENV / "Scripts" / "python.exe", "-I", *args]


def build_wheel() -> pathlib.Path:
    """The MechanicsSketches wheel, built without build isolation in the build environment, whose tools come from
    the build lock (hashes checked). Nothing is written into the checkout."""
    say("Build environment (hatchling from build-requirements.lock, hashes checked)")
    if BUILDENV.exists():
        shutil.rmtree(BUILDENV)
    run(py("-m", "venv", BUILDENV))
    run(bpy("-m", "pip", "install", "--require-hashes", "--no-deps", "--only-binary=:all:", "-r", BUILD_LOCK))
    wheels = WORK / "wheels"
    if wheels.exists():
        shutil.rmtree(wheels)
    say("MechanicsSketches wheel from the checkout")
    run(bpy("-m", "pip", "wheel", "--no-build-isolation", "--no-deps", "--wheel-dir", wheels, ROOT))
    found = sorted(wheels.glob("mechanicssketches-*.whl"))
    if len(found) != 1 or f"-{version()}-" not in found[0].name:
        raise SystemExit(f"Expected one wheel of version {version()} in {wheels}, found {[f.name for f in found]}.")
    check_wheel(found[0])
    return found[0]


def check_wheel(wheel: pathlib.Path) -> None:
    """The wheel holds the package and nothing else: modules at MechanicsSketches/, sub-folders that are packages
    (an __init__.py; their own sub-folders may hold data), no tests, no PDFs."""
    names = zipfile.ZipFile(wheel).namelist()
    pkg = [n for n in names if n.startswith(APP + "/")]
    other = [n for n in names if not n.startswith(APP + "/") and ".dist-info/" not in n]
    tops = sorted({n.split("/")[1] for n in pkg if n.count("/") >= 2})
    not_packages = [t for t in tops if f"{APP}/{t}/__init__.py" not in names]
    unwanted = [n for n in pkg if n.lower().endswith(".pdf") or "/tests/" in n or "__pycache__" in n]
    problems = ([f"outside the package: {x}" for x in other] + [f"folder without __init__.py: {APP}/{t}/" for t in
                not_packages] + [f"unwanted: {x}" for x in unwanted])
    if f"{APP}/__init__.py" not in names or f"{APP}/app.py" not in names:
        problems.append("MechanicsSketches/__init__.py or app.py missing")
    if problems:
        raise SystemExit(f"The wheel {wheel.name} holds more or less than the package (pyproject.toml, "
                         "[tool.hatch.build.targets.wheel] exclude):\n  " + "\n  ".join(problems))
    say(f"  {wheel.name}: {len(pkg)} files of the package; subpackages: {', '.join(tops) or 'none'}")


def install_packages(wheel: pathlib.Path) -> None:
    say("Packages from requirements.lock (binary wheels from PyPI, every file checked by its SHA-256)")
    run(py("-m", "pip", "install", "--require-hashes", "--no-deps", "--only-binary=:all:", "--no-compile",
           "--no-warn-script-location", "-r", LOCK))
    say("The MechanicsSketches wheel (no dependencies of its own: they are all in the lock)")
    run(py("-m", "pip", "install", "--no-deps", "--no-compile", "--no-warn-script-location", wheel))
    run(py("-m", "pip", "check"))


def lock_from_report(report: pathlib.Path, skip=("mechanicssketches",)) -> list:
    """Lines 'name==version --hash=sha256:...' of what pip's --report resolved (the local wheel left out)."""
    items = json.loads(report.read_text(encoding="utf-8"))["install"]
    lines = []
    for it in sorted(items, key=lambda i: i["metadata"]["name"].lower()):
        name, ver = it["metadata"]["name"], it["metadata"]["version"]
        if norm(name) in skip:
            continue
        info = it.get("download_info") or {}
        hashes = (info.get("archive_info") or {}).get("hashes") or {}
        h = hashes.get("sha256") or ((info.get("archive_info") or {}).get("hash") or "").partition("sha256=")[2]
        if not h or not info.get("url", "").startswith("https://"):
            raise SystemExit(f"pip's report gives no SHA-256 or no PyPI address for {name} {ver}.")
        lines.append(f"{name}=={ver} --hash=sha256:{h}")
    return lines


def write_lock(path: pathlib.Path, lines: list, source: pathlib.Path, what: str) -> None:
    head = (f"# Generated by `python installer/build_installer.py --lock` from installer/{source.name}:\n"
            f"# {what}. Every file with the SHA-256 PyPI publishes for it\n"
            f"# (binary wheels for CPython {PYTHON['version']}, Windows x64); installed with pip --require-hashes "
            "--no-deps.\n# Do not edit by hand.\n")
    path.write_text(head + "\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    say(f"  {path.name}: {len(lines)} entries")


def make_locks() -> None:
    """--lock: resolve build-constraints.txt (hatchling) and, with a wheel built by those tools, constraints.txt for
    MechanicsSketches[all]; write the lock files."""
    unpack_python(fetch_python())
    tmp = WORK / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    say("Resolving the build tools")
    run(py("-m", "pip", "install", "--dry-run", "--ignore-installed", "--only-binary=:all:", "-c", BUILD_CONSTRAINTS,
           "--report", tmp / "build-report.json", "hatchling"))
    write_lock(BUILD_LOCK, lock_from_report(tmp / "build-report.json"), BUILD_CONSTRAINTS,
               "the build backend hatchling and its dependencies")
    wheel = build_wheel()
    say("Resolving the dependencies of MechanicsSketches[all]")
    run(py("-m", "pip", "install", "--dry-run", "--ignore-installed", "--only-binary=:all:", "-c", CONSTRAINTS,
           "--report", tmp / "report.json", f"{wheel}[all]"))
    write_lock(LOCK, lock_from_report(tmp / "report.json"), CONSTRAINTS,
               "every dependency of MechanicsSketches[all] (editor and MCP server)")
    for problem in qt_problems(qt_version(locked_versions()["pyside6-essentials"])):
        say(f"  to be done by hand: {problem}")


# ---------------------------------------------------------------------------------------------- 4. clean-up
def pe_imports(path: pathlib.Path) -> list:
    """Names of the DLLs a PE file imports (import table and delay-load table)."""
    b = path.read_bytes()
    if b[:2] != b"MZ":
        return []
    pe = struct.unpack_from("<I", b, 0x3C)[0]
    nsec, optsize = struct.unpack_from("<H", b, pe + 6)[0], struct.unpack_from("<H", b, pe + 20)[0]
    opt = pe + 24
    dd = opt + (112 if struct.unpack_from("<H", b, opt)[0] == 0x20B else 96)
    secs = [(struct.unpack_from("<I", b, opt + optsize + i * 40 + 12)[0],
             max(struct.unpack_from("<I", b, opt + optsize + i * 40 + 8)[0],
                 struct.unpack_from("<I", b, opt + optsize + i * 40 + 16)[0]),
             struct.unpack_from("<I", b, opt + optsize + i * 40 + 20)[0]) for i in range(nsec)]

    def off(rva):
        for va, size, raw in secs:
            if va <= rva < va + size:
                return rva - va + raw
        return None
    names = []
    for idx, step, field in ((1, 20, 12), (13, 32, 4)):
        rva0 = struct.unpack_from("<I", b, dd + idx * 8)[0]
        o = off(rva0) if rva0 else None
        while o is not None and o + step <= len(b):
            rva = struct.unpack_from("<I", b, o + field)[0]
            no = off(rva) if rva else None
            if no is None:
                break
            names.append(b[no:b.index(b"\0", no)].decode("ascii", "replace"))
            o += step
    return names


def binaries(root: pathlib.Path) -> list:
    return [f for f in root.rglob("*") if f.suffix.lower() in (".dll", ".pyd", ".exe") and f.is_file()]


def trim_qt() -> float:
    """Removes Qt's tools (designer.exe, qmllint.exe, ...: GPL v3 with an exception for what they produce), the PySide6
    modules not in QT_KEEP, the plugin folders not in QT_PLUGINS_KEEP, the Qt libraries that nothing kept imports
    (directly or through another kept library), and kept plugins whose Qt libraries are gone. Returns the MB removed."""
    qt = RUNTIME / SP / "PySide6"                      # modules and Qt libraries lie next to each other
    plugins = qt / "plugins"
    gone = [f for f in qt.iterdir() if f.suffix in (".exe", ".pyi", ".lib")]
    modules = {f.name.split(".")[0] for f in qt.glob("Qt*.pyd")}
    if not QT_KEEP <= modules:
        raise SystemExit(f"PySide6 lacks the kept modules {sorted(QT_KEEP - modules)}.")
    gone += [qt / f"{m}.pyd" for m in sorted(modules - QT_KEEP)]
    gone += [d for d in plugins.iterdir() if d.is_dir() and d.name not in QT_PLUGINS_KEEP]
    mb = sum(size_mb(p) for p in gone)
    for p in gone:
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    # libraries (Qt's and PySide6's own): keep what the remaining modules need, directly or through another one
    libs = {f.name.lower(): f for f in qt.glob("*.dll")}
    needed, todo = set(), list(qt.glob("*.pyd"))
    while todo:
        for imp in pe_imports(todo.pop()):
            low = imp.lower()
            if low in libs and low not in needed:
                needed.add(low)
                todo.append(libs[low])
    for name, f in libs.items():
        if name not in needed:
            mb += size_mb(f)
            f.unlink()
    for f in list(plugins.rglob("*.dll")):            # plugins whose Qt libraries were removed (or never shipped)
        if any(i.lower().startswith("qt6") and not (qt / i).exists() for i in pe_imports(f)):
            say(f"  plugin {f.relative_to(plugins)} needs a Qt library that is not kept: removed")
            mb += size_mb(f)
            f.unlink()
    gpl = [str(f.relative_to(qt)) for f in qt.rglob("*") if f.is_file() and QT_GPL_ONLY.search(f.name)]
    if gpl:
        raise SystemExit("Parts of Qt that are GPL only are still in the stage:\n  " + "\n  ".join(gpl))
    return mb


def trim() -> None:
    """TRIM, the test suites (TRIM_DIR_NAMES) and the Qt modules that are not kept."""
    say("Leaving out what the installation does not need")
    missing = [p for p in TRIM if not (RUNTIME / p).exists()]
    if missing:
        raise SystemExit("TRIM names files the stage does not have (the wheels changed; look at TRIM again):\n  "
                         + "\n  ".join(missing))
    total = 0.0
    for p, why in TRIM.items():
        path = RUNTIME / p
        mb = size_mb(path)
        total += mb
        shutil.rmtree(path) if path.is_dir() else path.unlink()
        say(f"  {p} ({mb:.1f} MB): {why}")
    tests = [d for d in (RUNTIME / SP).rglob("*") if d.is_dir() and d.name in TRIM_DIR_NAMES]
    tests = [d for d in tests if not any(p in tests for p in d.parents)]
    mb = sum(size_mb(d) for d in tests)
    for d in tests:
        shutil.rmtree(d)
    total += mb
    say(f"  {len(tests)} test folders of packages ({mb:.1f} MB)")
    mb = trim_qt()
    total += mb
    say(f"  Qt modules other than {', '.join(sorted(QT_KEEP))}, with their libraries and plugins ({mb:.1f} MB)")
    say(f"  {total:.0f} MB left out in all")


def unresolved_imports() -> list:
    """Imports of the stage's binaries that resolve neither inside the stage (by name), nor to a part of Windows
    (System32, or an API set), nor are allowed by KNOWN_MISSING. The Visual C++ runtime does not count as a part of
    Windows: vc_runtime_gaps checks it on its own."""
    names = {f.name.lower() for f in binaries(RUNTIME)}
    system32 = pathlib.Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    out = []
    for f in binaries(RUNTIME):
        for imp in pe_imports(f):
            low = imp.lower()
            if low in names or low in KNOWN_MISSING or low.startswith(("api-ms-win-", "ext-ms-win-")):
                continue
            if not VC_RUNTIME.match(low) and (system32 / low).exists():
                continue
            out.append(f"{f.relative_to(RUNTIME)} imports {imp}")
    return out


def vc_runtime_gaps() -> list:
    """Bundled binaries that import a Visual C++ runtime DLL which is neither next to python.exe (where the loader
    looks for every module) nor, for a name with a hash, among the stage's copies that the packages load themselves.
    The build machine's System32 would hide such a gap."""
    names = {f.name.lower() for f in binaries(RUNTIME)}
    return [f"{f.relative_to(RUNTIME)} imports {imp}" for f in binaries(RUNTIME) for imp in pe_imports(f)
            if VC_RUNTIME.match(imp) and imp.lower() not in KNOWN_MISSING
            and not (RUNTIME / imp).exists() and not (HASHED.search(imp) and imp.lower() in names)]


def file_version(path: pathlib.Path) -> tuple | None:
    """The four numbers of a file's version (Windows' version resource), or None."""
    b = path.read_bytes()
    i = b.find(b"\xbd\x04\xef\xfe")                        # VS_FIXEDFILEINFO signature
    if i < 0:
        return None
    ms, ls = struct.unpack_from("<II", b, i + 8)
    return ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF


def dotted(v: tuple | None) -> str:
    return ".".join(map(str, v)) if v else "without a version"


def vc_versions(root: pathlib.Path) -> dict:
    """{path relative to root: version} of the Microsoft runtime files."""
    return {f.relative_to(root): file_version(f) for f in sorted(root.rglob("*.dll")) if VC_RUNTIME.match(f.name)}


def vc_runtime_problems(root: pathlib.Path) -> list:
    """What is wrong with the Visual C++ runtime files under root (a runtime folder). A process has one DLL per name,
    the first one loaded, and hands it to every component that asks for that name, also to the shell extensions of
    other programs. So: none older than VC_MINIMUM; one version per name; and the files under their own names (without
    a hash) are one set of one version, next to python.exe."""
    found = vc_versions(root)
    out = [f"{f} {dotted(v)} is older than {dotted(VC_MINIMUM)}" for f, v in found.items() if not v or v < VC_MINIMUM]
    for name in sorted({f.name.lower() for f in found}):
        same = {f: v for f, v in found.items() if f.name.lower() == name}
        if len(set(same.values())) > 1:
            out.append(f"{name} in different versions: " + ", ".join(f"{f} {dotted(v)}" for f, v in same.items()))
    plain = {f: v for f, v in found.items() if not HASHED.search(f.name)}
    if len(set(plain.values())) > 1:
        out.append("not one set of one version: " + ", ".join(f"{f} {dotted(v)}" for f, v in plain.items()))
    out += [f"{f} is not next to python.exe" for f in plain if len(f.parts) > 1]
    return out


def install_vc_runtime() -> None:
    """The files of VC_RUNTIME_SOURCE, unmodified, next to python.exe (those of Python among them are replaced)."""
    src = VC_RUNTIME_SOURCE
    say(f"Visual C++ runtime {src['version']} from Microsoft")
    package = download(src["url"], DOWNLOADS / src["file"], src["sha256"])
    with zipfile.ZipFile(package) as z:
        for name in src["names"]:
            old = file_version(RUNTIME / name) if (RUNTIME / name).exists() else None
            (RUNTIME / name).write_bytes(z.read(src["folder"] + name))
            got = dotted(file_version(RUNTIME / name))
            if got != src["version"]:
                raise SystemExit(f"{name} in {package.name} has version {got}, VC_RUNTIME_SOURCE says {src['version']}.")
            say(f"  {name} {got}" + (f" (replaces Python's {dotted(old)})" if old else ""))


def records() -> list:
    return sorted((RUNTIME / SP).glob("*.dist-info/RECORD"))


def prune_records() -> None:
    """The RECORD of every distribution without the files that were left out: it lists what is there."""
    dropped = 0
    for record in records():
        with open(record, encoding="utf-8", newline="") as f:
            rows = [r for r in csv.reader(f) if r]
        kept = [r for r in rows if (RUNTIME / SP / r[0]).exists()]
        dropped += len(rows) - len(kept)
        with open(record, "w", encoding="utf-8", newline="") as f:
            csv.writer(f, lineterminator="\n").writerows(kept)
    say(f"  {dropped} entries of files left out removed from the packages' RECORD files")


def record_problems() -> list:
    """Files of the installed distributions that are missing or differ from the SHA-256 in their RECORD."""
    out = []
    for record in records():
        with open(record, encoding="utf-8", newline="") as f:
            for path, digest, _size in filter(None, csv.reader(f)):
                file = RUNTIME / SP / path
                if not file.is_file():
                    out.append(f"{path} is missing")
                elif digest.startswith("sha256="):
                    got = base64.urlsafe_b64encode(bytes.fromhex(sha256(file))).rstrip(b"=").decode()
                    if got != digest[7:]:
                        out.append(f"{path} was changed")
    return out


def clean_tree() -> None:
    scripts = RUNTIME / "Scripts"
    if scripts.exists():                          # shims with the build interpreter's path; nothing uses them
        shutil.rmtree(scripts)
    for f in (RUNTIME / SP).glob("*.dist-info/direct_url.json"):
        f.unlink()
    for f in RUNTIME.rglob("*.pdb"):              # debug symbols of the runtime (about 60 MB), not needed to run
        f.unlink()
    trim()
    prune_records()
    wrong = record_problems()
    if wrong:
        raise SystemExit("The packages differ from their RECORD files:\n  " + "\n  ".join(wrong[:50]))
    say("  every remaining file of the packages is as its RECORD states")
    install_vc_runtime()
    bad = unresolved_imports()
    if bad:
        raise SystemExit("Binaries of the stage import DLLs that are neither in the stage nor part of Windows "
                         "(did TRIM or QT_KEEP remove too much?):\n  " + "\n  ".join(bad))
    say("  every import of every binary resolves inside the stage or to Windows")
    gaps = vc_runtime_gaps()
    if gaps:
        raise SystemExit("Binaries import a Visual C++ runtime DLL that is not in the stage:\n  " + "\n  ".join(gaps))
    say("  every import of a Visual C++ runtime DLL resolves to the files next to python.exe (numpy's to its own copy)")
    for d in list(RUNTIME.rglob("__pycache__")):
        shutil.rmtree(d)
    say("Compiling every module (unchecked-hash .pyc, file names relative to the runtime)")
    # -B: the compiling interpreter writes no .pyc of its own imports (they would carry absolute paths); -f: every
    # file is compiled anew
    r = subprocess.run([str(c) for c in py("-B", "-m", "compileall", "-q", "-f", "-j", "0", "--invalidation-mode",
                                           "unchecked-hash", "-s", RUNTIME, RUNTIME / "Lib")],
                       env=clean_env(), capture_output=True, text=True)
    failed = [x for x in r.stdout.splitlines() if x.startswith("*** Error compiling")]
    say(f"  compileall exit code {r.returncode}; {len(failed)} file(s) not compiled" +
        "".join(f"\n    {x}" for x in failed[:10]))


def find_build_paths() -> list:
    """Staged files that contain this machine's build folder, checkout or home folder (UTF-8 or UTF-16, either
    slash, any case)."""
    needles = set()
    for p in {str(ROOT), str(WORK), str(pathlib.Path.home())}:
        for v in {p, p.replace("\\", "/"), p.replace("\\", "\\\\")}:
            needles.add(re.escape(v.encode("utf-8")))
            needles.add(re.escape(v.encode("utf-16-le")))
    pattern = re.compile(b"|".join(sorted(needles)), re.I)
    hits = []
    for f in STAGE.rglob("*"):
        if f.is_file() and pattern.search(f.read_bytes()):
            hits.append(f.relative_to(STAGE))
    return hits


# ---------------------------------------------------------------------------------------------- 5. check
SKETCH = """\
import sys
import MechanicsSketches as ms
s = ms.create_sketch("smoke test")
ms.add_beam(s, 0, 0, 300, 0, scale_factor=30)
ms.add_pinned_support(s, 0, 0, scale_factor=30)
ms.add_roller_support(s, 300, 0, scale_factor=30)
ms.add_force(s, 150, 0, angle_deg=90, scale_factor=30, annotation=r"$F_1$")
ms.add_text(s, 150, -60, "plain text label", fontsize=12)
ms.save_sketch(s, sys.argv[1])
"""

# run inside the staged interpreter: renders the labels of a sketch to SVG through the package's own API and lists
# the DLLs the process has loaded
LABEL_PROBE = """\
import ctypes, sys
from ctypes import wintypes
import MechanicsSketches as ms
s = ms.create_sketch("labels")
ms.add_beam(s, 0, 0, 300, 0, scale_factor=30)
ms.add_force(s, 150, 0, angle_deg=90, scale_factor=30, annotation=r"$F_1$")
ms.render(s, filename=sys.argv[1])
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)
mods = (wintypes.HMODULE * 4096)()
need = wintypes.DWORD()
proc = k32.GetCurrentProcess()
psapi.EnumProcessModules.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
psapi.EnumProcessModules(proc, mods, ctypes.sizeof(mods), ctypes.byref(need))
buf = ctypes.create_unicode_buffer(1024)
k32.GetModuleFileNameW.argtypes = [wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
with open(sys.argv[2], "w", encoding="utf-8") as out:
    for h in mods[: need.value // ctypes.sizeof(wintypes.HMODULE)]:
        k32.GetModuleFileNameW(h, buf, 1024)
        out.write(buf.value + "\\n")
"""


def check_vc_runtime() -> None:
    """The rules for the Visual C++ runtime files, and what they are for: a component built with a current toolset can
    use the msvcp140.dll of the process. Independent of what is installed on the build machine."""
    problems = vc_runtime_problems(RUNTIME)
    if problems:
        raise SystemExit("The Visual C++ runtime files of the stage would crash components built with a newer toolset "
                         "(shell extensions in the native file dialogs):\n  " + "\n  ".join(problems))
    say("  Visual C++ runtime files, none older than " + dotted(VC_MINIMUM) + ", one version per name:"
        + "".join(f"\n    {f} {dotted(v)}" for f, v in vc_versions(RUNTIME).items()))
    ok, evidence = native_dialogs.mutex_check(RUNTIME, WORK / "tmp", clean_env(minimal_path=True))
    if not ok:
        raise SystemExit(evidence)
    say(f"  {evidence}")


def check_native_dialogs(strict: bool) -> None:
    """The editor survives Windows' own file dialogs with the shell extensions of this machine in its process."""
    say("  native file dialogs of the staged editor (they open on the screen and close by themselves)")
    for action in native_dialogs.ACTIONS:
        ok, evidence = native_dialogs.dialog_check(RUNTIME, WORK / "tmp", clean_env(minimal_path=True), action)
        if ok:
            say(f"  {evidence}")
        else:
            warn(evidence, strict, "--release")


def check_runtime(require_mcp_server: bool) -> str:
    """Every module of CHECK_IMPORTS imports in the staged interpreter (cwd outside the checkout, -I); MCP_SERVER
    is imported when it exists."""
    code = ("import importlib, importlib.util, sys\n"
            f"for m in {CHECK_IMPORTS!r}:\n"
            "    importlib.import_module(m)\n"
            f"spec = importlib.util.find_spec({MCP_SERVER!r})\n"
            "if spec is None:\n"
            "    mcp_server = 'missing'\n"
            "else:\n"
            f"    mod = importlib.import_module({MCP_SERVER!r})\n"
            "    if not callable(getattr(mod, 'main', None)):\n"
            f"        raise SystemExit({MCP_SERVER!r} + ' has no main() (the entry point mechanicssketches-mcp)')\n"
            "    mcp_server = 'present'\n"
            "import MechanicsSketches, matplotlib, mcp\n"
            "from MechanicsSketches.gui import qt\n"
            "from importlib.metadata import version\n"
            "print(sys.version.split()[0], MechanicsSketches.__version__, qt.API, qt.BINDING_VERSION, qt.QT_VERSION,\n"
            "      matplotlib.__version__, version('mcp'), mcp_server)\n"
            "print(MechanicsSketches.__file__)\n")
    out = subprocess.run([str(c) for c in py("-B", "-c", code)], env=clean_env(minimal_path=True),
                         capture_output=True, text=True, cwd=WORK)
    if out.returncode != 0:
        raise SystemExit(f"The staged runtime fails the import check:\n{out.stdout}\n{out.stderr}")
    first, location = out.stdout.strip().splitlines()[-2:]
    pyv, msv, api, binding, qt, mpl, mcpv, mcp_server = first.split()
    say(f"  Python {pyv}, MechanicsSketches {msv}, {api} {binding} (Qt {qt}), matplotlib {mpl}, mcp {mcpv}: all of "
        f"{len(CHECK_IMPORTS)} modules import")
    if not pathlib.Path(location).resolve().is_relative_to(RUNTIME.resolve()):
        raise SystemExit(f"MechanicsSketches was imported from {location}, not from the stage.")
    if msv != version():
        raise SystemExit(f"The staged package reports version {msv}, the checkout {version()}.")
    if mcp_server == "missing":
        warn(f"{MCP_SERVER} is not in the checkout: the installation has no MCP server yet", require_mcp_server,
             "--require-mcp-server / --release")
    else:
        say(f"  {MCP_SERVER} imports and has main()")
    return msv


# run inside the staged interpreter like the shortcut (python -I -m MechanicsSketches.app imports the package and the
# module before main() runs): a QApplication that exists at that point keeps the platform it was made with
WINDOW_PROBE = """\
import os
os.environ.pop("QT_QPA_PLATFORM", None)
import MechanicsSketches.app
from MechanicsSketches.gui.qt import QApplication
app = QApplication.instance()
print("none" if app is None else app.platformName())
"""


def check_editor_window(strict: bool) -> None:
    """The shortcut's editor can open a window: before main() runs, no QApplication may exist on Qt's offscreen
    platform (which the package selects for library use), since main() cannot change the platform of an existing
    QApplication. Needs no display."""
    r = subprocess.run([str(c) for c in py("-c", WINDOW_PROBE)], env=clean_env(minimal_path=True),
                       capture_output=True, text=True, cwd=WORK, timeout=300)
    if r.returncode != 0:
        raise SystemExit(f"The window probe failed:\n{r.stdout}\n{r.stderr}")
    platform = r.stdout.strip().splitlines()[-1]
    if platform == "offscreen":
        warn("importing MechanicsSketches.app already creates a QApplication on Qt's offscreen platform (qt_renderer "
             "does so at import): the editor that the shortcut starts runs offscreen and shows NO window", strict,
             "--release")
    else:
        say(f"  the shortcut's editor can open a window (QApplication before main(): {platform})")


def smoke_test(strict: bool) -> None:
    """The editor as the shortcuts start it (python -I -m MechanicsSketches.app), with its --smoke-test: offscreen,
    it opens a sketch that the staged package wrote and exports it to PDF; then without a file. PATH holds only
    Windows' own folders (no TeX, no typst, no other Python or Qt); matplotlib's cache is a new folder."""
    d = WORK / "smoke"
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    env = clean_env(minimal_path=True)
    env["MPLCONFIGDIR"] = str(d / "matplotlib")
    (d / "make_sketch.py").write_text(SKETCH, encoding="utf-8")
    run(py(d / "make_sketch.py", d / "sketch.msketch"), env=env, cwd=d)
    for args, pdf in (([d / "sketch.msketch"], d / "sketch.pdf"), ([], d / "empty.pdf")):
        r = subprocess.run([str(c) for c in py("-m", "MechanicsSketches.app", *args, "--smoke-test", pdf)],
                           env=env, cwd=d, capture_output=True, text=True, timeout=300)
        ok = r.returncode == 0 and pdf.exists() and pdf.read_bytes()[:5] == b"%PDF-" and pdf.stat().st_size > 500
        if not ok:
            raise SystemExit(f"The editor's smoke test failed (exit code {r.returncode}, {pdf.name} "
                             f"{pdf.stat().st_size if pdf.exists() else 'missing'}):\n{r.stdout}\n{r.stderr}")
        say(f"  editor --smoke-test {' '.join(a.name for a in args) or '(no file)'}: exit 0, "
            f"{pdf.name} {pdf.stat().st_size:,} bytes")
    (d / "probe.py").write_text(LABEL_PROBE, encoding="utf-8")
    r = subprocess.run([str(c) for c in py(d / "probe.py", d / "labels.svg", d / "modules.txt")], env=env, cwd=d,
                       capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise SystemExit(f"The label probe failed:\n{r.stdout}\n{r.stderr}")
    sysroot = pathlib.Path(os.environ.get("SystemRoot", r"C:\Windows")).resolve()
    foreign, vc = [], []
    for line in (d / "modules.txt").read_text(encoding="utf-8").splitlines():
        p = pathlib.Path(line).resolve()
        if p.is_relative_to(RUNTIME.resolve()):
            continue
        if p.is_relative_to(sysroot) and not VC_RUNTIME.match(p.name):
            continue
        (vc if VC_RUNTIME.match(p.name) else foreign).append(line)
    if foreign or vc:
        raise SystemExit("The editor loaded DLLs from outside the installation and Windows (or a Visual C++ runtime "
                         "from the system):\n  " + "\n  ".join(foreign + vc))
    n = len((d / "modules.txt").read_text(encoding="utf-8").splitlines())
    say(f"  all {n} DLLs of the rendering process come from the stage or from Windows (no Visual C++ runtime of the "
        "system)")
    svg = (d / "labels.svg").read_text(encoding="utf-8", errors="replace")
    if "$F_1$" in svg:
        warn("the label $F_1$ is NOT typeset without TeX: the default text mode (auto -> mpl_latex) needs a LaTeX "
             "installation and otherwise shows the raw text; see installer/README.md, Known limitations", strict,
             "--release")
    else:
        say("  the label $F_1$ is typeset (vector paths) without TeX and typst")


# ---------------------------------------------------------------------------------------------- 6. licences
def distributions() -> list:
    out = []
    for d in sorted((RUNTIME / SP).glob("*.dist-info")):
        meta = email.parser.Parser().parsestr((d / "METADATA").read_text(encoding="utf-8", errors="replace"))
        out.append({"name": meta["Name"], "version": meta["Version"], "meta": meta, "dir": d})
    return out


def locked_versions() -> dict:
    return {norm(line.split("==")[0]): line.split("==")[1].split()[0]
            for line in LOCK.read_text(encoding="utf-8").splitlines() if "==" in line and not line.startswith("#")}


def qt_version(pyside6: str) -> str:
    """The version of Qt in a PySide6: its first three numbers (6.8.2.1 is a second PySide6 for Qt 6.8.2)"""
    return ".".join(pyside6.split(".")[:3])


def source_archives() -> list:
    """The entries of sources.lock: (name, version, url, SHA-256). The names are those of the archives, not PyPI's."""
    out = []
    for line in SOURCES_LOCK.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        m = re.fullmatch(r"([\w.-]+)==([\w.]+) (https://\S+/([^/\s]+)) ([0-9a-f]{64})", line.strip())
        if not m or m[1] not in m[4] or m[2] not in m[4]:
            raise SystemExit(f"{SOURCES_LOCK.name}: not 'name==version url sha256', or the file of the address is not of "
                             f"that name and version:\n  {line}")
        out.append((m[1], m[2], m[3], m[5]))
    names = [name for name, *_ in out]
    if len(set(names)) != len(names):
        raise SystemExit(f"{SOURCES_LOCK.name} names an archive twice: {', '.join(names)}")
    return out


def qt_problems(qt: str) -> list:
    """What does not belong to this version of Qt: the licence texts of the third-party code inside Qt and shiboken6
    (the titles of the sections in third_party_native.txt) and the source archives in sources.lock."""
    versions = {"Qt": qt, "shiboken6": locked_versions()["shiboken6"]}
    titles = re.findall(r"^[^\n]* \(in (Qt|shiboken6) ([^\s()]+)\)$", NATIVE.read_text(encoding="utf-8"), re.M)
    out = []
    for product, version in versions.items():
        found = sorted({v for p, v in titles if p == product}) or ["no version"]
        if found != [version]:
            out.append(f"{NATIVE.name}: the licence texts of the code inside {product} are of {', '.join(found)}, not of "
                       f"{product} {version} (run installer/qt_attributions.py)")
    archives = {name: version for name, version, *_ in source_archives()}
    versions = {n: locked_versions()["pyside6-essentials"] if n == "pyside-setup" else qt for n in QT_SOURCES}
    out += [f"{SOURCES_LOCK.name}: the source archive {name} is {archives.get(name, 'missing')}, needed is {version}"
            for name, version in versions.items() if archives.get(name) != version]
    return out


def unlocked() -> list:
    """Installed distributions that are not in requirements.lock (pip comes with the runtime, MechanicsSketches is
    the checkout)."""
    pinned = locked_versions()
    return [f"{d['name']} {d['version']}" for d in distributions()
            if pinned.get(norm(d["name"])) != d["version"] and norm(d["name"]) not in {"pip", "mechanicssketches"}]


def native_key(f: pathlib.Path) -> str:
    return re.sub(r"-[0-9a-f]{32}\.dll$", "-<h>.dll", str(f.relative_to(RUNTIME)).lower())


def uncovered_native() -> tuple:
    """(DLLs that NATIVE_COVERAGE does not list, listed DLLs that are missing, .pyd files in no RECORD)."""
    found = {native_key(f) for f in RUNTIME.rglob("*.dll")}
    recorded = set()
    for rec in (RUNTIME / SP).glob("*.dist-info/RECORD"):
        for line in rec.read_text(encoding="utf-8").splitlines():
            recorded.add(line.split(",")[0].replace("/", "\\").lower())
    stray = [str(f.relative_to(RUNTIME)) for f in RUNTIME.rglob("*.pyd")
             if not str(f.relative_to(RUNTIME)).lower().startswith("dlls\\")
             and str(f.relative_to(RUNTIME / SP)).lower() not in recorded]
    return sorted(found - NATIVE_COVERAGE.keys()), sorted(NATIVE_COVERAGE.keys() - found), stray


def licence_of(meta) -> str:
    if meta["License-Expression"]:
        return meta["License-Expression"].strip()
    classifiers = [c.split("::")[-1].strip() for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
    text = (meta["License"] or "").strip()
    short = text.splitlines()[0][:100] if text and len(text) < 200 else ""
    return "; ".join(x for x in [short, *classifiers] if x) or "see the licence text below"


def licence_files(d: pathlib.Path, meta) -> list:
    files = []
    for name in meta.get_all("License-File") or []:
        for f in (d / "licenses" / name, d / name):
            if f.is_file() and f not in files:
                files.append(f)
    for f in sorted(d.rglob("*")):
        if f.is_file() and LICENCE_NAMES.match(f.name) and f not in files:
            files.append(f)
    return files


def write_licences(out: pathlib.Path, v: str) -> int:
    rule = "=" * 100
    python_licence = RUNTIME / "LICENSE.txt"
    if not python_licence.is_file():
        raise SystemExit(f"No licence file of Python in the runtime ({python_licence}).")
    ptext = python_licence.read_text(encoding="utf-8", errors="replace")
    # the PSF licence, the terms of Tcl/Tk (by their copyright holders), bzip2 and Microsoft's conditions
    for word in ("PYTHON SOFTWARE FOUNDATION LICENSE", "Scriptics Corporation", "bzip2", "Microsoft Distributable Code"):
        if word not in ptext:
            raise SystemExit(f"Python's LICENSE.txt no longer mentions {word!r}: check the licence notes.")
    index = [f"Python {PYTHON['version']} (python-build-standalone {PYTHON['release']})  PSF-2.0; with Tcl/Tk, bzip2 "
             "and Microsoft's conditions for its runtime files",
             "Libraries compiled into Python, Qt 6 and the code it contains, the Microsoft runtime files  see the "
             "second part"]
    parts = [f"{rule}\nPython {PYTHON['version']}, built by python-build-standalone "
             f"(github.com/astral-sh/python-build-standalone, release {PYTHON['release']})\n{rule}\n"
             "The licence file the runtime ships (runtime/LICENSE.txt): the PSF licence and Python's history, the "
             "terms of Tcl/Tk and bzip2, and Microsoft's conditions for its runtime files. The other libraries "
             "compiled into Python (OpenSSL, libffi, expat, libmpdec, zlib and more) follow in the second part.\n\n"
             + ptext,
             f"{rule}\nSecond part: native libraries (installer/third_party_native.txt of the source)\n{rule}\n"
             + NATIVE.read_text(encoding="utf-8")]
    n = 0
    for d in distributions():
        n += 1
        meta = d["meta"]
        lic = licence_of(meta)
        urls = [meta["Home-page"]] + [u.split(",", 1)[-1].strip() for u in meta.get_all("Project-URL") or []]
        url = next((u for u in urls if u), "")
        index.append(f"{d['name']} {d['version']}  {lic}")
        head = f"{rule}\n{d['name']} {d['version']}\nLicence: {lic}" + (f"\nHome: {url}" if url else "") + f"\n{rule}\n"
        files = licence_files(d["dir"], meta)
        body = "\n\n".join(f"--- {f.relative_to(d['dir'])} ---\n" + f.read_text(encoding="utf-8", errors="replace")
                           for f in files)
        if norm(d["name"]) in ("pyside6-essentials", "shiboken6"):    # the wheel holds only Qt's commercial note
            body = ("Used here under the GNU Lesser General Public License version 3 (LGPL v3). Its text and that "
                    "of the GPL v3, which it supplements, is in LGPL-3.0.txt next to this file. "
                    "See THIRD_PARTY_NOTICES.txt.")
        elif not files:
            body = (meta["License"] or "").strip() or "(No licence text is included in the distribution; see its home page.)"
        parts.append(head + body)
    header = (f"MechanicsSketches {v} for Windows: third-party software\n\n"
              "The installation contains the following software besides MechanicsSketches itself (whose licence is "
              "in LICENSE.txt;\nTHIRD_PARTY_NOTICES.txt explains the licence of the installation as a whole). Each "
              "part keeps its own licence; the texts\nfollow the list: first Python, then the native libraries that "
              "the packages' own metadata does not cover,\nthen every Python distribution with the licence files it "
              "ships. Generated when the installer was built.\n\n"
              + "\n".join(f"  {x}" for x in index) + "\n\n")
    text = header + "\n\n".join(p.rstrip() for p in parts) + "\n"
    out.write_text(text.replace("\r\n", "\n"), encoding="utf-8", newline="\r\n")
    return n


def notice_values(v: str, src: dict) -> dict:
    pinned = locked_versions()
    if src["commit"] is None:
        source = "built from a copy that is not a git checkout"
    else:
        source = f"commit {src['commit']}" + (" with uncommitted changes" if src["dirty"] else "")
    return {"version": v, "source": source, "repo": REPO_URL, "python": PYTHON["version"],
            "pyside6": pinned["pyside6-essentials"], "shiboken6": pinned["shiboken6"],
            "qt": qt_version(pinned["pyside6-essentials"]),
            "qt_series": qt_version(pinned["pyside6-essentials"]).rpartition(".")[0],
            "archives": "\n".join(f"      {url.rpartition('/')[2]}" for _, _, url, _ in source_archives()),
            "vc_runtime": VC_RUNTIME_SOURCE["version"]}


def write_notes(v: str, src: dict) -> None:
    licence = (ROOT / "LICENSE").read_text(encoding="utf-8")
    (STAGE / "LICENSE.txt").write_text(licence, encoding="utf-8", newline="\r\n")
    notices = NOTICES.read_text(encoding="utf-8").format(**notice_values(v, src))
    (STAGE / "THIRD_PARTY_NOTICES.txt").write_text(notices, encoding="utf-8", newline="\r\n")
    # the wizard's page before the installation (InfoBeforeFile): the notice, then the MIT licence of the package
    (WORK / "INFO_PAGE.txt").write_text(
        notices.rstrip() + "\n\n" + "-" * 70 + "\nLICENSE.txt (MechanicsSketches)\n\n" + licence,
        encoding="utf-8", newline="\r\n")
    (STAGE / LGPL.name).write_text(LGPL.read_text(encoding="utf-8"), encoding="utf-8", newline="\r\n")
    shutil.copy2(ICON, STAGE / "mechanicssketches.ico")
    (STAGE / MARKER).write_text(
        f"This folder is an installation of MechanicsSketches (AppId {APP_ID}).\n"
        "Its installer and uninstaller recognise the folder by this file; they replace and remove only the folder "
        "runtime and the files they installed.\n", encoding="utf-8", newline="\r\n")
    (STAGE / "BUILD_INFO.txt").write_text(
        f"MechanicsSketches {v}\n"
        f"Source: {REPO_URL}, {notice_values(v, src)['source']}\n"
        f"Python: CPython {PYTHON['version']}, python-build-standalone release {PYTHON['release']} "
        f"({PYTHON['file']}, SHA-256 {PYTHON['sha256']})\n"
        f"Packages: installer/requirements.lock, SHA-256 {sha256(LOCK)}\n"
        f"Visual C++ runtime: {VC_RUNTIME_SOURCE['version']} ({VC_RUNTIME_SOURCE['file']} from "
        f"download.visualstudio.microsoft.com, SHA-256 {VC_RUNTIME_SOURCE['sha256']}): "
        f"{', '.join(VC_RUNTIME_SOURCE['names'])} next to python.exe; the vcruntime140 files of Python and the copies in "
        "PySide6 and shiboken6 are replaced by them\n"
        "Left out of the packages (installer/build_installer.py: TRIM, TRIM_DIR_NAMES, QT_KEEP): "
        + "; ".join(sorted(TRIM)) + "; every folder named " + ", ".join(sorted(TRIM_DIR_NAMES))
        + "; the PySide6 modules other than " + ", ".join(sorted(QT_KEEP))
        + " with the Qt libraries and plugins only they need. The RECORD files of the packages do not list what was "
        "left out; no other file of a package was changed.\n",
        encoding="utf-8", newline="\r\n")


def stage(src: dict, require_mcp_server: bool, release: bool) -> None:
    v = version()
    unpack_python(fetch_python())
    wheel = build_wheel()
    install_packages(wheel)
    clean_tree()
    say("Checking the staged runtime")
    check_vc_runtime()
    check_runtime(require_mcp_server or release)
    check_editor_window(release)
    smoke_test(release)
    check_native_dialogs(release)
    extra = unlocked()
    if extra:
        raise SystemExit("Installed distributions not fixed by requirements.lock: " + ", ".join(extra))
    say("  every distribution as in requirements.lock")
    new, missing, stray = uncovered_native()
    if new or stray:
        raise SystemExit("Native code without a checked licence (NATIVE_COVERAGE, third_party_native.txt):\n  "
                         + "\n  ".join(new + [f"{p} (in no RECORD)" for p in stray]))
    if missing:
        raise SystemExit("NATIVE_COVERAGE lists DLLs that the stage does not have (update it):\n  "
                         + "\n  ".join(missing))
    n_pyd = len(list(RUNTIME.rglob("*.pyd")))
    say(f"  every .dll of the runtime is one of the {len(NATIVE_COVERAGE)} listed in NATIVE_COVERAGE; the {n_pyd} "
        ".pyd files are extension modules of Python (DLLs\\) or of a distribution whose RECORD lists them")
    write_notes(v, src)
    qt = dotted((file_version(RUNTIME / SP / "PySide6/Qt6Core.dll") or ())[:3])
    problems = qt_problems(qt)
    for problem in problems:
        warn(problem, release, "--release")
    if not problems:
        say(f"  licence texts of the code inside Qt and source archives (sources.lock): of Qt {qt}, as Qt6Core.dll")
    n = write_licences(STAGE / "THIRD_PARTY_LICENSES.txt", v)
    say(f"THIRD_PARTY_LICENSES.txt: Python, the native libraries and {n} distributions; THIRD_PARTY_NOTICES.txt")
    hits = find_build_paths()
    if hits:
        raise SystemExit("Staged files contain a path of this machine:\n  " + "\n  ".join(map(str, hits[:50])))
    files = [f for f in STAGE.rglob("*") if f.is_file()]
    say(f"Staged: {len(files):,} files, {sum(f.stat().st_size for f in files) / 1e6:,.0f} MB, no path of this "
        f"machine in them")


# ---------------------------------------------------------------------------------------------- 7. Inno Setup
def find_iscc(given: str | None) -> pathlib.Path:
    candidates = [given, os.environ.get("ISCC"), shutil.which("ISCC"), shutil.which("iscc")]
    for var in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(var)
        if base:
            sub = "Programs/Inno Setup 6" if var == "LOCALAPPDATA" else "Inno Setup 6"
            candidates.append(str(pathlib.Path(base) / sub / "ISCC.exe"))
    for c in candidates:
        if c and pathlib.Path(c).is_file():
            return pathlib.Path(c)
    raise SystemExit("ISCC.exe (Inno Setup 6) not found: pass --iscc, set ISCC, or put it on the PATH.")


def compile_installer(iscc: pathlib.Path) -> pathlib.Path:
    v = version()
    DIST.mkdir(parents=True, exist_ok=True)
    target = DIST / f"MechanicsSketches-Setup-{v}.exe"
    if target.exists():
        target.unlink()
    say(f"Compiling the installer with {iscc} (a few minutes)")
    subprocess.run([str(iscc), "/Qp", f"/DAppVersion={v}", f"/DVersionNumeric={numeric(v)}", f"/DStageDir={STAGE}",
                    f"/DRepoDir={ROOT}", f"/DOutputDir={DIST}", f"/DInfoPage={WORK / 'INFO_PAGE.txt'}", str(ISS)],
                   check=True)
    if not target.exists():
        raise SystemExit(f"ISCC finished but {target} is missing.")
    say(f"\nInstaller: {target}\n  {target.stat().st_size:,} bytes, SHA-256 {sha256(target)}")
    return target


def fetch_sources() -> list:
    """The source archives of sources.lock into dist/sources (hash-checked); returns their paths."""
    say("Source archives (sources.lock)")
    out = []
    for _, _, url, digest in source_archives():
        cached = download(url, DOWNLOADS / "sources" / url.rsplit("/", 1)[1], digest)
        target = DIST / "sources" / cached.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(cached, target)
        out.append(target)
    say(f"  {len(out)} archives, {sum(map(size_mb, out)):.0f} MB, to be published next to the Setup")
    other = sorted(f.name for f in (DIST / "sources").glob("*") if f not in out)
    if other:
        say(f"  not of this version, do not publish: {', '.join(other)}")
    return out


def write_sums(files: list) -> pathlib.Path:
    sums = DIST / "SHA256SUMS.txt"
    sums.write_text("".join(f"{sha256(f)}  {f.relative_to(DIST).as_posix()}\n" for f in files), encoding="utf-8",
                    newline="\n")
    say(f"{sums}:\n  " + sums.read_text(encoding="utf-8").strip().replace("\n", "\n  "))
    return sums


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build MechanicsSketches-Setup-<version>.exe (see the docstring).")
    ap.add_argument("--work-dir", help=f"work folder (default: the environment variable {ENV_WORK}, else "
                                       "build/installer in the checkout); the Setup lands in its dist/")
    ap.add_argument("--iscc", help="path of ISCC.exe (Inno Setup 6); else ISCC, the PATH, the usual folders")
    ap.add_argument("--stage-only", action="store_true", help="stage <work>/stage and stop")
    ap.add_argument("--skip-stage", action="store_true", help="compile the installer from the existing stage")
    ap.add_argument("--allow-dirty", action="store_true",
                    help="build from a working tree with uncommitted changes (BUILD_INFO.txt says so)")
    ap.add_argument("--allow-synced-work-dir", action="store_true",
                    help="build even in a folder that a Nextcloud/ownCloud client synchronises")
    ap.add_argument("--require-mcp-server", action="store_true",
                    help=f"stop when {MCP_SERVER} is missing (instead of a warning)")
    ap.add_argument("--release", action="store_true",
                    help="a release build: every warning of the checks stops the build (implies --require-mcp-server)")
    ap.add_argument("--lock", action="store_true",
                    help="write requirements.lock and build-requirements.lock anew, then stop")
    args = ap.parse_args(argv)
    if sys.platform != "win32":
        raise SystemExit("The installer is built on Windows.")
    started = time.monotonic()
    set_work_dir(args.work_dir)
    check_work_dir(args.allow_synced_work_dir)
    if args.lock:
        make_locks()
        return
    src = check_source(args.allow_dirty)
    iscc = None if args.stage_only else find_iscc(args.iscc)     # fail early, before the long steps
    if args.release and (args.allow_dirty or args.skip_stage):
        raise SystemExit("--release builds from a clean checkout and stages anew (no --allow-dirty, no --skip-stage).")
    if not args.skip_stage:
        stage(src, args.require_mcp_server, args.release)
    elif not (RUNTIME / "pythonw.exe").exists():
        raise SystemExit(f"No stage in {STAGE}: run without --skip-stage first.")
    if not args.stage_only:
        if not (WORK / "INFO_PAGE.txt").exists():
            write_notes(version(), src)
        setup = compile_installer(iscc)
        write_sums([setup, *fetch_sources()])
    say(f"Done in {(time.monotonic() - started) / 60:.1f} minutes.")
    if WARNINGS:
        say(f"\nBUILT WITH {len(WARNINGS)} WARNING(S) - not fit for a release (--release stops on them):\n  - "
            + "\n  - ".join(WARNINGS))


if __name__ == "__main__":
    main()
