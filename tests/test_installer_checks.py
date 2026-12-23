# -*- coding: utf-8 -*-
"""The checks of the installer build that need no stage: the rules for the Visual C++ runtime files, the RECORD files
of the packages, the licence texts and source archives of Qt, and the refusal of test_setup.py to run over a real
installation. (The build itself runs the mutex and dialog checks of installer/native_dialogs.py.)"""
import base64
import hashlib
import io
import json
import os
import pathlib
import re
import struct
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the installer is built on Windows")
INSTALLER = pathlib.Path(__file__).resolve().parent.parent / "installer"


@pytest.fixture
def build(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(INSTALLER))
    import build_installer
    monkeypatch.setattr(build_installer, "RUNTIME", tmp_path / "runtime")
    return build_installer


@pytest.fixture
def setup_test(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(INSTALLER))
    import test_setup
    monkeypatch.setattr(test_setup, "UNINSTALL_KEY", r"Software\MechanicsSketches-no-such-key")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    return test_setup


def _dll(path, *version):
    """A file with nothing but the version resource that the build reads."""
    a, b, c, d = version
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"MZ" + b"\0" * 62 + b"\xbd\x04\xef\xfe" + struct.pack("<III", 0x10000, a << 16 | b, c << 16 | d))


def _good_stage(root):
    for name in ("msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        _dll(root / name, 14, 52, 37029, 0)
    _dll(root / "Lib/site-packages/numpy.libs" / f"msvcp140-{'a' * 32}.dll", 14, 40, 33810, 0)


def test_one_current_runtime_set_passes(build, tmp_path):
    _good_stage(tmp_path)
    assert build.vc_runtime_problems(tmp_path) == []


def test_the_crash_of_1_5_0_is_found(build, tmp_path):
    """PyQt5-Qt5's msvcp140.dll 14.26 in Qt5\\bin, Python's vcruntime140.dll 14.44 next to python.exe."""
    qt = tmp_path / "Lib/site-packages/PyQt5/Qt5/bin"
    _dll(tmp_path / "vcruntime140.dll", 14, 44, 35211, 0)
    _dll(qt / "vcruntime140.dll", 14, 26, 28720, 3)
    _dll(qt / "msvcp140.dll", 14, 26, 28720, 3)
    text = "\n".join(build.vc_runtime_problems(tmp_path))
    assert "msvcp140.dll 14.26.28720.3 is older than 14.40" in text
    assert "vcruntime140.dll in different versions" in text
    assert "msvcp140.dll is not next to python.exe" in text


@pytest.mark.parametrize("place, version, message", [
    ("msvcp140.dll", (14, 39, 0, 0), "older than 14.40"),
    ("msvcp140_1.dll", (14, 50, 0, 0), "not one set of one version"),
    ("Lib/site-packages/x/msvcp140.dll", (14, 52, 37029, 0), "not next to python.exe"),
    ("Lib/site-packages/x/msvcp140.dll", (14, 60, 0, 0), "in different versions"),
    (f"Lib/site-packages/x.libs/msvcp140-{'b' * 32}.dll", (14, 29, 0, 0), "older than 14.40"),
])
def test_one_wrong_runtime_file_is_found(build, tmp_path, place, version, message):
    _good_stage(tmp_path)
    _dll(tmp_path / place, *version)
    assert message in "\n".join(build.vc_runtime_problems(tmp_path))


def test_runtime_source_is_consistent(build):
    src = build.VC_RUNTIME_SOURCE
    assert src["sha256"] in src["url"] and src["url"].endswith("/" + src["file"])
    assert tuple(map(int, src["version"].split("."))) >= build.VC_MINIMUM
    assert all(name in build.NATIVE_COVERAGE for name in src["names"])
    text = (INSTALLER / "third_party_native.txt").read_text(encoding="utf-8")
    assert src["version"].removesuffix(".0") in text and src["file"].removesuffix(".vsix") in text


def test_record_files_list_what_is_there(build):
    site = build.RUNTIME / "Lib/site-packages"
    info = site / "pkg-1.0.dist-info"
    info.mkdir(parents=True)
    (site / "kept, with comma.py").write_bytes(b"x = 1\n")
    digest = base64.urlsafe_b64encode(hashlib.sha256(b"x = 1\n").digest()).rstrip(b"=").decode()
    (info / "RECORD").write_text(f'"kept, with comma.py",sha256={digest},6\nleft_out.dll,sha256=abc,3\n'
                                 "pkg-1.0.dist-info/RECORD,,\n", encoding="utf-8")
    assert build.record_problems() == ["left_out.dll is missing"]
    build.prune_records()
    assert build.record_problems() == []
    assert "left_out" not in (info / "RECORD").read_text(encoding="utf-8")
    (site / "kept, with comma.py").write_bytes(b"x = 2\n")
    assert build.record_problems() == ["kept, with comma.py was changed"]


# ------------------------------------------------------------------ licence texts and source archives of Qt
@pytest.fixture
def attributions(monkeypatch):
    monkeypatch.syspath_prepend(str(INSTALLER))
    import qt_attributions
    return qt_attributions


def _replaced(monkeypatch, build, name, tmp_path, old, new):
    """The file of a constant of build_installer.py, with a text replaced"""
    text = getattr(build, name).read_text(encoding="utf-8")
    assert old in text
    (tmp_path / name).write_text(text.replace(old, new), encoding="utf-8")
    monkeypatch.setattr(build, name, tmp_path / name)


def test_licences_and_sources_are_of_the_locked_qt(build):
    """Fails after an update of PySide6 until third_party_native.txt and sources.lock have followed."""
    assert build.qt_problems(build.qt_version(build.locked_versions()["pyside6-essentials"])) == []


def test_another_qt_is_found(build, monkeypatch, tmp_path):
    text = "\n".join(build.qt_problems("6.99.0"))
    assert "the code inside Qt are of" in text and "not of Qt 6.99.0" in text
    assert all(f"the source archive {name} is" in text for name in ("qtbase", "qtsvg", "qtimageformats"))
    assert "shiboken6" not in text and "pyside-setup" not in text
    version = build.locked_versions()["shiboken6"]
    _replaced(monkeypatch, build, "NATIVE", tmp_path, f"(in shiboken6 {version})", "(in shiboken6 6.0.0)")
    assert "inside shiboken6 are of 6.0.0" in "\n".join(build.qt_problems("6.99.0"))
    (tmp_path / "NATIVE").write_text("no sections\n", encoding="utf-8")
    assert "inside Qt are of no version" in "\n".join(build.qt_problems("6.99.0"))


def test_version_of_qt_in_a_pyside6(build):
    assert build.qt_version("6.12.1") == "6.12.1"
    assert build.qt_version("6.8.2.1") == "6.8.2"


def test_a_missing_source_archive_is_found(build, monkeypatch, tmp_path):
    _replaced(monkeypatch, build, "SOURCES_LOCK", tmp_path, "\nqtsvg==", "\n# qtsvg==")
    problems = build.qt_problems(build.qt_version(build.locked_versions()["pyside6-essentials"]))
    assert len(problems) == 1 and "qtsvg is missing" in problems[0]


@pytest.mark.parametrize("line", [
    "qtbase==6.1.0 https://example.org/qtbase-src-6.1.0.tar.xz " + "a" * 63,        # not a SHA-256
    "qtbase==6.1.0 http://example.org/qtbase-src-6.1.0.tar.xz " + "a" * 64,         # not https
    "qtbase==6.1.0 https://example.org/qtbase-src-6.2.0.tar.xz " + "a" * 64,        # another version
    "qtbase==6.1.0 https://example.org/qtsvg-src-6.1.0.tar.xz " + "a" * 64,         # another archive
    "\n".join(["qtbase==6.1.0 https://example.org/qtbase-src-6.1.0.tar.xz " + "a" * 64] * 2),
])
def test_wrong_lines_of_sources_lock_stop(build, monkeypatch, tmp_path, line):
    (tmp_path / "sources.lock").write_text("# comment\n\n" + line + "\n", encoding="utf-8")
    monkeypatch.setattr(build, "SOURCES_LOCK", tmp_path / "sources.lock")
    with pytest.raises(SystemExit):
        build.source_archives()


def test_several_source_archives_are_fetched(build, monkeypatch, tmp_path):
    """Names that are no PyPI packages, more than one entry; hashes checked, no network."""
    files = {f"https://example.org/{n}-src-6.1.0.tar.xz": n.encode() * 100 for n in ("pyside-setup", "qtbase", "qtsvg")}
    lines = [f"{url.rpartition('/')[2].removesuffix('-src-6.1.0.tar.xz')}==6.1.0 {url} {hashlib.sha256(data).hexdigest()}"
             for url, data in files.items()]
    (tmp_path / "sources.lock").write_text("# comment\n" + "\n".join(lines) + "\n", encoding="utf-8")
    monkeypatch.setattr(build, "SOURCES_LOCK", tmp_path / "sources.lock")
    monkeypatch.setattr(build, "DOWNLOADS", tmp_path / "downloads")
    monkeypatch.setattr(build, "DIST", tmp_path / "dist")
    asked = []
    monkeypatch.setattr(build.urllib.request, "urlopen",
                        lambda req, timeout: asked.append(req.full_url) or io.BytesIO(files[req.full_url]))
    got = build.fetch_sources()
    assert [f.name for f in got] == [url.rpartition("/")[2] for url in files] and asked == list(files)
    assert [f.read_bytes() for f in got] == list(files.values())
    sums = build.write_sums(got).read_text(encoding="utf-8")
    assert f"{hashlib.sha256(b'qtbase' * 100).hexdigest()}  sources/qtbase-src-6.1.0.tar.xz\n" in sums
    build.fetch_sources()
    assert asked == list(files)                                    # the second run takes the files that are there
    files["https://example.org/qtsvg-src-6.1.0.tar.xz"] = b"something else"
    (tmp_path / "downloads" / "sources" / "qtsvg-src-6.1.0.tar.xz").unlink()
    with pytest.raises(SystemExit, match="has SHA-256"):
        build.fetch_sources()


def test_notices_name_every_source_archive(build):
    values = build.notice_values("1.0", {"commit": "abc", "dirty": False})
    text = build.NOTICES.read_text(encoding="utf-8").format(**values)
    assert "{" not in text
    for _, _, url, _ in build.source_archives():
        assert url.rpartition("/")[2] in text and url.rpartition("/")[0] in text


def test_sections_table_and_coverage_agree(build, attributions):
    """third_party_native.txt, qt6_attributions.md and the decisions of qt_attributions.py are of one run, and every
    file they name is one that the build knows."""
    text = build.NATIVE.read_text(encoding="utf-8")
    sections = re.findall(rf"^{attributions.RULE}\n([^\n]*) \(in (?:Qt|shiboken6) [^\n]*\)\nFiles: ([^\n]*)\nLicence: \S.*\n"
                          rf"Text from: https://\S.*\n{attributions.RULE}\n(?=\S)", text, re.M)
    rows = [[c.strip() for c in line.split(" | ")] for line in attributions.TABLE.read_text(encoding="utf-8").splitlines()
            if " | yes | " in line]
    assert len(rows) == len(attributions.INCLUDED) == len(sections) + len(attributions.NO_SECTION)
    names = {" ".join(x for x in (r[0].removeprefix("| "), r[1]) if x) for r in rows}
    assert {title for title, _ in sections} == names
    covered = {n.removeprefix("lib\\site-packages\\") for n in build.NATIVE_COVERAGE}
    assert {p.replace("/", "\\").lower() for p in attributions.SHIPPED} == {
        n for n in covered if n.startswith(("pyside6\\", "shiboken6\\"))}
    shipped = {"runtime\\Lib\\site-packages\\" + p.replace("/", "\\") for p in attributions.SHIPPED}
    assert {f for _, files in sections for f in files.split(", ")} <= shipped
    assert {m for m, _ in attributions.SHIPPED.values()} == set(attributions.MODULES) == set(build.QT_SOURCES)


def test_an_unknown_part_of_qt_stops(attributions):
    assert attributions.decision("qtbase", "src/3rdparty/zlib", "zlib")[0] is True
    assert attributions.decision("qtbase", "src/3rdparty/wayland/protocols/new", "new")[0] is False
    for unknown in (("qtbase", "src/3rdparty/new", "new"), ("qtbase", "src/3rdparty/zlib", "zlib-2"),
                    ("qtsvg", "src/3rdparty/zlib", "zlib")):
        with pytest.raises(SystemExit, match="0 decisions"):
            attributions.decision(*unknown)


def test_a_section_holds_the_whole_text(attributions, tmp_path):
    """Licence files of the entry, or of its SPDX identifier; copyright lines that the text lacks go first."""
    folder = tmp_path / "src/3rdparty/x"
    folder.mkdir(parents=True)
    (tmp_path / "LICENSES").mkdir()
    (tmp_path / "LICENSES/MIT.txt").write_text("MIT text \u00a9\n  as it is \n", encoding="utf-8")
    (folder / "COPYING").write_text("\nCopyright (C)  2001 A. Author\n\nText.\n\n", encoding="utf-8")
    where = {"qtbase": (tmp_path, "6.1.0")}
    entry = json.loads('{"Id": "x", "Name": "X", "Version": "1.2", "License": "MIT License", "LicenseId": "MIT",'
                       ' "LicenseFile": "COPYING", "Copyright": ["Copyright \u00a9 2001 A. Author", "Copyright 2002 B"]}')
    text = attributions.section(where, "qtbase", "src/3rdparty/x", entry, ["Qt6Core.dll", "qtiff.dll"])
    url = "https://code.qt.io/cgit/qt/qtbase.git/plain/"
    assert text == (f"{attributions.RULE}\nX 1.2 (in Qt 6.1.0)\n"
                    "Files: runtime\\Lib\\site-packages\\PySide6\\Qt6Core.dll, "
                    "runtime\\Lib\\site-packages\\PySide6\\plugins\\imageformats\\qtiff.dll\nLicence: MIT License (MIT)\n"
                    f"Text from: {url}src/3rdparty/x/COPYING?h=v6.1.0; copyright lines from "
                    f"{url}src/3rdparty/x/qt_attribution.json?h=v6.1.0\n{attributions.RULE}\n"
                    "Copyright 2002 B\n\nCopyright (C)  2001 A. Author\n\nText.\n")
    del entry["LicenseFile"], entry["Copyright"]
    text = attributions.section(where, "qtbase", "src/3rdparty/x", entry, ["Qt6Core.dll"])
    assert text.endswith(f"{url}LICENSES/MIT.txt?h=v6.1.0\n{attributions.RULE}\nMIT text \u00a9\n  as it is \n")


def test_source_files_under_the_gpl_only_stop(attributions, tmp_path):
    qt = "// SPDX-License-Identifier: LicenseRef-Qt-Commercial OR "
    (tmp_path / "a.cpp").write_text(qt + "LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only\n", encoding="utf-8")
    assert attributions.own_licences(tmp_path, ".") == "1 LGPL-3.0-only (or GPL, commercial)"
    (tmp_path / "b.h").write_text(qt + "GPL-3.0-only\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="GPL only"):
        attributions.own_licences(tmp_path, ".")


# ------------------------------------------------------------------ the test of a built Setup
def _install(setup_test, folder):
    folder.mkdir(parents=True)
    (folder / setup_test.MARKER).write_text(f"MechanicsSketches (AppId {setup_test.APP_ID}).\n", encoding="utf-8")


def test_setup_test_runs_without_another_installation(setup_test, tmp_path):
    setup_test.refuse_other_installation(tmp_path / "install", allowed=False)


def test_setup_test_refuses_a_registered_installation(setup_test, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(setup_test, "registered_folder", lambda: str(tmp_path / "real"))
    with pytest.raises(SystemExit) as stop:
        setup_test.refuse_other_installation(tmp_path / "install", allowed=False)
    assert str(tmp_path / "real") in str(stop.value.code)         # a message: exit code 1
    setup_test.refuse_other_installation(tmp_path / "install", allowed=True)
    assert "WARNING" in capsys.readouterr().out
    setup_test.refuse_other_installation(tmp_path / "real", allowed=False)      # its own earlier test installation


def test_setup_test_refuses_an_installation_without_an_entry(setup_test, tmp_path):
    default = pathlib.Path(os.environ["LOCALAPPDATA"]) / "Programs" / "MechanicsSketches"
    _install(setup_test, default)
    with pytest.raises(SystemExit) as stop:
        setup_test.refuse_other_installation(tmp_path / "install", allowed=False)
    assert str(default) in str(stop.value.code)


def test_setup_test_checks_before_it_runs_anything(setup_test, tmp_path, monkeypatch):
    """Also before the removal of a leftover test installation, whose uninstaller deletes the shared entry."""
    monkeypatch.setattr(setup_test, "registered_folder", lambda: str(tmp_path / "real"))
    monkeypatch.setattr(setup_test.subprocess, "run", lambda *a, **k: pytest.fail(f"started {a}"))
    leftover = tmp_path / "work" / "test-setup" / "install"
    leftover.mkdir(parents=True)
    (leftover / "unins000.exe").write_bytes(b"MZ")
    with pytest.raises(SystemExit):
        setup_test.main([str(tmp_path / "Setup.exe"), "--work-dir", str(tmp_path / "work")])
    assert (leftover / "unins000.exe").exists()
