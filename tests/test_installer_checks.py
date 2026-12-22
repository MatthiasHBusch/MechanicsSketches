# -*- coding: utf-8 -*-
"""The checks of the installer build that need no stage: the rules for the Visual C++ runtime files, the RECORD files
of the packages, and the refusal of test_setup.py to run over a real installation. (The build itself runs the mutex
and dialog checks of installer/native_dialogs.py.)"""
import base64
import hashlib
import os
import pathlib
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
