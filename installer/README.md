# Windows installer

`MechanicsSketches-Setup-<version>.exe` installs the editor with its own Python and every package, for people
without Python: Windows 10 or 11, 64-bit, per user, without administrator rights.

## What the Setup does

- Installs into `%LOCALAPPDATA%\Programs\MechanicsSketches` (about 290 MB, 9,900 files): `runtime\` (CPython 3.13
  with MechanicsSketches, PySide6, matplotlib, the MCP SDK and what they need), the icon, `LICENSE.txt`,
  `THIRD_PARTY_NOTICES.txt`, `THIRD_PARTY_LICENSES.txt`, `BUILD_INFO.txt` (version, commit, Python) and the marker file
  `mechanicssketches-installation.txt`.
- It installs only into a new or empty folder, or over an earlier installation of MechanicsSketches (recognised by
  the marker file with the AppId), which it replaces; it refuses any other folder and folders that are links
  (junctions). Files put next to the program stay, but everything in `runtime\` belongs to the program.
- Start menu entry *MechanicsSketches* and, if ticked, a desktop icon. Both run
  `runtime\pythonw.exe -I -m MechanicsSketches.app` in the Documents folder (`-I`: no `PYTHONPATH`, no user site,
  so another Python on the machine cannot interfere).
- Task *Open sketches (.msketch) with MechanicsSketches* (ticked by default): the file type `.msketch` for the
  current user (HKCU), with the icon; double-clicking a sketch runs the same command with the file.
- At the end it can start the editor. Setup and uninstall wait while an editor window or the MCP server is running
  (the named mutexes `MechanicsSketchesEditor` and `MechanicsSketchesMCP`).
- Uninstall (Windows Settings, *Apps*, *Installed apps*, *MechanicsSketches*) removes the program, its shortcuts and
  the file type (the latter only while it still points to MechanicsSketches). It asks whether to delete the settings
  folder `%LOCALAPPDATA%\MechanicsSketches`; the default answer is No. Sketches are never touched.
- MCP clients (Claude Desktop and others) start the MCP server of an installation with
  `<installation folder>\runtime\python.exe -I -m MechanicsSketches.mcp_server` (once the package has that module).
- The wizard is in English or German (Windows' language). Before the installation it shows the licence information
  (an information page; nothing has to be accepted, see Licences).

## Building

Prerequisites: Windows 10/11 x64; any Python 3.11.4 or later on the PATH (the build script uses only the standard
library; it downloads its own Python for the installation); Inno Setup 6 (tested with 6.7.3; found through `--iscc`,
the variable `ISCC`, the PATH, `%ProgramFiles(x86)%\Inno Setup 6` or `%LOCALAPPDATA%\Programs\Inno Setup 6`); git;
internet access to github.com, pypi.org, files.pythonhosted.org, download.visualstudio.microsoft.com and download.qt.io
(which passes downloads on to a mirror); about 1.5 GB free in the work folder; a desktop session for the check of the
native file dialogs (three dialogs open on the screen for about a minute in all and close by themselves; do not click
into them).

From a clean checkout (the build refuses uncommitted changes; `--allow-dirty` for test builds):

```
python installer/build_installer.py --work-dir D:\MechanicsSketches-build
```

The work folder holds the downloads (kept for the next run), the stage, the build environment and `dist\` with
`MechanicsSketches-Setup-<version>.exe`, `SHA256SUMS.txt` and `sources\` (the archives named in `sources.lock`).
Instead of `--work-dir` the environment variable `MECHANICSSKETCHES_BUILD_DIR` works too; without either,
the build uses `build\installer\` in the checkout and puts the Setup into `dist\` of the checkout (both git-ignored).

The author's working copy under `C:\lib` is synchronised by Nextcloud, so build there only with `--work-dir` pointing
outside it (or build from a separate clone): the build writes about 1 GB. It stops when its work folder lies inside a
folder that a Nextcloud/ownCloud client synchronises (it looks for the client's `.sync_*.db`), unless
`--allow-synced-work-dir` is given.

Time and size (December 2026, a desktop PC with a fast connection): under 3 minutes from a fresh clone and an empty work
folder, the downloads (about 150 MB: Python 49 MB, the wheels) included, but not the source archives (another 74 MB); ISCC takes under a minute of that. The native
file dialogs add about a minute. Setup about 70 MB (estimated from the stage); installed about 290 MB (without the
trimming it would be about 470 MB).

The build stops loudly on: a hash that does not match, a wheel that holds more than the package, a dependency
conflict (`pip check`), a file of a package that differs from its RECORD, a binary whose imports no longer resolve
after trimming, a Visual C++ runtime DLL that the stage lacks, that is too old or that exists in two versions (see
below), an import or smoke-test failure, a DLL loaded from outside the installation and Windows, a `.dll` without a
recorded licence (`NATIVE_COVERAGE`), a distribution not in the lock, a path of the build machine in a staged file.
Four findings are warnings, repeated at the end, and failures with `--release`: no `MechanicsSketches.mcp_server`, an
editor that would start on Qt's offscreen platform (no window), LaTeX labels that are not typeset without a TeX
installation, an editor that does not survive the native file dialogs (or could not open them).

Options: `--stage-only`, `--skip-stage` (compile the Setup from an existing stage), `--allow-dirty`, `--lock`,
`--require-mcp-server`, `--release`, `--iscc PATH`. The docstring of `build_installer.py` describes every step.

## The Visual C++ runtime

A process has one DLL per name: the `msvcp140.dll` that Qt loads is also the one that the shell extensions of other
programs get when Windows' file dialog brings them into the editor's process. The copy of 2020 (14.26) in the wheel
PyQt5-Qt5 5.15.2, which the Setup shipped before PySide6, crashed the editor a few seconds after every Open, Save or
Export dialog had appeared, on machines with an extension built with a recent toolset (found with the Nextcloud client's
`NCOverlays.dll`): code built with Visual Studio 2022 17.10 or later creates `std::mutex` as a constant, and the old DLL
follows a null pointer in it. Microsoft's rule is that the runtime must be at least as new as the newest toolset used by
any component of the process.

So the build puts one set of a current version next to `python.exe`, where the loader looks first, and leaves the copies
in `PySide6` and `shiboken6` (14.44, two files 14.24) out. The files come from Microsoft's own server
(`VC_RUNTIME_SOURCE`, pinned by SHA-256). `vc_runtime_problems` stops the build on a file older than 14.40, on two
versions of one name and on a set that is not of one version; `native_dialogs.py` locks such a mutex through the staged
DLL (on every machine) and opens the editor's real dialogs (with the extensions of the build machine). To check a
runtime folder without any Setup run:

```
python installer/native_dialogs.py <installation folder>\runtime --work-dir D:\MechanicsSketches-build
```

This is about the installation only: the editor installed with pip and PyQt5 into another Python still uses the old
copies of the PyQt5-Qt5 wheel, unless that Python has a newer `msvcp140.dll` next to its `python.exe` (Anaconda has one).

## Testing a built Setup

```
python installer/test_setup.py D:\MechanicsSketches-build\dist\MechanicsSketches-Setup-<version>.exe --work-dir D:\MechanicsSketches-build
```

It installs silently into `<work>\test-setup\install` (no shortcuts, no file type), runs the installed Python
(imports, `--smoke-test` with and without a sketch) with a PATH without TeX and typst, starts the editor as the
shortcut does and waits for its window (then ends that process), opens its native file dialogs, installs over it,
checks that a foreign folder is refused, uninstalls silently and reads the Setup logs. It prints a verification
matrix; exit code 0 when all pass. The window and dialog checks need a desktop session (`--no-gui` skips them).

Do not run it for a user who has MechanicsSketches installed: the AppId is fixed, so the test installation would take
over the uninstall entry of the real one and delete it at the end. The test refuses that (exit code 1); use another
Windows account or machine, or uninstall first. `--allow-replacing-installation` overrides it.

## Locks and updates

- `constraints.txt`: the versions of a tested environment (`pip freeze` of a venv of the bundled Python in which the
  test suite passed, without test tools). `build-constraints.txt`: hatchling and its dependencies.
- `sources.lock`: the source archives of Qt, PySide6 and shiboken6 (74 MB), which the build downloads into
  `dist\sources\` to be published next to the Setup; kept by hand. Their version must be that of PySide6 in
  `requirements.lock`: otherwise the build warns, and `--release` stops.
- `requirements.lock`, `build-requirements.lock`: generated, with the SHA-256 that PyPI publishes:
  ```
  python installer/build_installer.py --lock --work-dir D:\MechanicsSketches-build
  ```
  Then review the difference. If a wheel brings a new `.dll`, the build stops until `NATIVE_COVERAGE` in
  `build_installer.py` and `third_party_native.txt` cover it. If a wheel no longer has a file listed in `TRIM`, the
  build stops too.
- A new Python: a new `PYTHON` entry in `build_installer.py` (URL and SHA-256 from the release's `SHA256SUMS`), then
  `--lock`.
- The Visual C++ runtime, before every release: the newest released version in `VC_RUNTIME_SOURCE` (the comment there
  says where the address and the SHA-256 are), also in `third_party_native.txt`.
- A new Qt module used by the package: add it to `QT_KEEP` (the build removes every other PySide6 module with the Qt
  libraries and plugins only it needs) and check the licences of what it brings: some modules of the wheel are GPL only
  (`QT_GPL_ONLY`; the build stops when one is in the stage).
- A new PySide6: compare the figures of both bindings first (`tests/test_qt_binding.py` covers the known differences;
  Qt 6.11 introduced a black frame around labels in PDFs). Then the source and the licence texts of the code inside Qt;
  until both are of the new version, the build warns (it reads the version of `Qt6Core.dll`), and `--release` stops:
  1. `sources.lock`: the archives of the new version. Compare each download with the checksum published next to it
     (`<address>.sha256`) and enter the SHA-256 of the file.
  2. Unpack the archives into an empty folder outside the checkout, and make a stage (`--stage-only`).
  3. Write the sections of `third_party_native.txt` and the table `qt6_attributions.md` anew:
     ```
     python -I installer/qt_attributions.py --sources <folder> --stage D:\MechanicsSketches-build\stage
     ```
     It stops at every third-party part of Qt that it has no decision for (and at strings that are no longer in the
     DLLs). Look in the CMake files of Qt whether the part is compiled into a file that the installation has, and add the
     decision with its reason to the script. A Qt module that is new in the installation also needs its source archive
     in `QT_SOURCES` (`build_installer.py`) and `MODULES` (`qt_attributions.py`).
  4. Review the difference and commit.
- The icon: `python tools/make_icon.py --preview <folder>` draws `installer/mechanicssketches.ico` (needs Pillow).

## Cutting a release

1. Update the Visual C++ runtime (see Locks and updates), set `__version__` in `__init__.py`, commit, and make sure
   the working tree is clean.
2. Build with `--release` (every warning becomes a failure) from that commit, then test:
   ```
   python installer/build_installer.py --release --work-dir D:\MechanicsSketches-build
   python installer/test_setup.py D:\MechanicsSketches-build\dist\MechanicsSketches-Setup-<version>.exe --work-dir D:\MechanicsSketches-build
   ```
3. Tag the commit `v<version>` and push the tag.
4. Create the GitHub release `v<version>` and attach from `dist\`: `MechanicsSketches-Setup-<version>.exe`,
   `SHA256SUMS.txt` and every archive in `sources\` that `SHA256SUMS.txt` lists (`pyside-setup-`, `qtbase-`,
   `qtimageformats-` and `qtsvg-everywhere-src-<Qt version>.tar.xz`). The archives are not optional:
   `THIRD_PARTY_NOTICES.txt` in the installation says that the source of Qt and PySide6 is on that page. Keep them there
   as long as the Setup is offered.

## Known limitations

- The Setup is not signed. Browsers may flag the download as uncommon (Edge: *...* menu of the download, *Keep*,
  *Show more*, *Keep anyway*), and Windows SmartScreen warns for every newly downloaded copy ("Windows protected your
  PC"): click *More info*, then *Run anyway*.
- Text rendering: the default text mode `auto` typesets labels with `$...$` through matplotlib with
  `text.usetex=True`, which needs a LaTeX installation (MiKTeX, TeX Live) on the PATH. Without one, such a label shows
  its raw text (`$F_1$`) in plain Times New Roman. `mpl_mathtext` needs nothing external (matplotlib's own math
  typesetting and fonts); `typst` needs the typst program on the PATH; `qt` shows the raw text. The library function
  `mpl_render` (the matplotlib renderer) uses LaTeX for every text. The build checks this (see above).
- matplotlib keeps its font cache in `%USERPROFILE%\.matplotlib`; the uninstaller does not remove it.
- Only x64; Windows 10 or later.
- The Visual C++ runtime is as new as the release: a shell extension built with a toolset newer than that is outside
  Microsoft's rule again (see The Visual C++ runtime).

## Licences

MechanicsSketches is MIT. The installation also contains Qt, PySide6 and shiboken6 under the LGPL v3, as separate files
that the user may replace; `THIRD_PARTY_NOTICES.txt` (from `installer/THIRD_PARTY_NOTICES.txt`) says so, how, and where
the source code is, and `LGPL-3.0.txt` holds the texts of the LGPL v3 and the GPL v3. Qt's GPL-only modules and tools
are left out. `THIRD_PARTY_LICENSES.txt` holds Python's licence, the curated texts of `installer/third_party_native.txt`
(libraries compiled into Python, the Visual C++ runtime, PySide6, Qt and the third-party code in it, from Qt's
`qt_attribution.json` files; `qt6_attributions.md` says for each of their entries whether it is in the installation, and
why) and the licence files of every installed distribution. Files left out of the packages are listed in `BUILD_INFO.txt`
and taken out of the packages' RECORD files; no other file of a package is changed. The Visual C++ runtime files are Microsoft Distributable Code: Microsoft lets
licensed users of Visual Studio (the free Community edition counts) distribute them with their applications, so whoever
publishes a Setup needs such a licence.