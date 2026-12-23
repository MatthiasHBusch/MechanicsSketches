"""The licence texts of the third-party code inside the Qt and PySide6 files of the installation: writes the sections
"... (in Qt <version>)" at the end of third_party_native.txt and the table qt6_attributions.md, from the
qt_attribution.json files of the source archives. Standard library only; run it after every update of PySide6:

    python -I installer/qt_attributions.py --sources D:\\qt-src --stage D:\\MechanicsSketches-build\\stage

--sources: a folder that holds the unpacked archives of installer/sources.lock (<name>-everywhere-src-<version>, directly
in it or one folder deeper). --stage: the stage that build_installer.py --stage-only made, to compare with the files that
are shipped. Nothing from the archives is run (-I: no module is imported from the current folder).

What to do with each entry is data in this file: SHIPPED (the files and the source folder of each), INCLUDED (entries
whose code the build files of Qt compile into a shipped file) and OMITTED (entries whose code they do not, with the
reason). The rule: when in doubt, include. An entry without a decision, a decision without an entry and a shipped Qt file
that is not in SHIPPED stop the script, so a new version cannot bring something unseen. The marks in INCLUDED are strings
and tables of the source that must be found in the shipped file; they support a decision, they do not replace the look at
the build files.
"""
import argparse
import json
import pathlib
import posixpath
import re
import struct
import zlib

HERE = pathlib.Path(__file__).resolve().parent
NATIVE = HERE / "third_party_native.txt"
TABLE = HERE / "qt6_attributions.md"
RULE = "-" * 100
# source archive -> (product in the titles, address of a file at the tag of the version)
MODULES = {m: ("Qt", f"https://code.qt.io/cgit/qt/{m}.git/plain/{{}}?h=v{{}}")
           for m in ("qtbase", "qtsvg", "qtimageformats")}
MODULES["pyside-setup"] = ("shiboken6", "https://code.qt.io/cgit/pyside/pyside-setup.git/plain/{}?h=v{}")
# the first generated section of third_party_native.txt; everything from there on is replaced
GENERATED = re.compile(rf"^{RULE}\n[^\n]*\(in (?:Qt|shiboken6) [^\n()]+\)\n", re.M)

# every file of Qt, PySide6 and shiboken6 with native code, except the .pyd modules: (source archive, source folder)
IMAGE = "src/plugins/imageformats/"
SHIPPED = {
    "PySide6/Qt6Core.dll": ("qtbase", "src/corelib"),
    "PySide6/Qt6Gui.dll": ("qtbase", "src/gui"),
    "PySide6/Qt6Widgets.dll": ("qtbase", "src/widgets"),
    "PySide6/Qt6PrintSupport.dll": ("qtbase", "src/printsupport"),
    "PySide6/Qt6Svg.dll": ("qtsvg", "src/svg"),
    "PySide6/Qt6SvgWidgets.dll": ("qtsvg", "src/svgwidgets"),
    "PySide6/plugins/iconengines/qsvgicon.dll": ("qtsvg", "src/plugins/iconengines/svgiconengine"),
    "PySide6/plugins/imageformats/qgif.dll": ("qtbase", IMAGE + "gif"),
    "PySide6/plugins/imageformats/qicns.dll": ("qtimageformats", IMAGE + "icns"),
    "PySide6/plugins/imageformats/qico.dll": ("qtbase", IMAGE + "ico"),
    "PySide6/plugins/imageformats/qjpeg.dll": ("qtbase", IMAGE + "jpeg"),
    "PySide6/plugins/imageformats/qsvg.dll": ("qtsvg", IMAGE + "svg"),
    "PySide6/plugins/imageformats/qtga.dll": ("qtimageformats", IMAGE + "tga"),
    "PySide6/plugins/imageformats/qtiff.dll": ("qtimageformats", IMAGE + "tiff"),
    "PySide6/plugins/imageformats/qwbmp.dll": ("qtimageformats", IMAGE + "wbmp"),
    "PySide6/plugins/imageformats/qwebp.dll": ("qtimageformats", IMAGE + "webp"),
    "PySide6/plugins/platforms/qminimal.dll": ("qtbase", "src/plugins/platforms/minimal"),
    "PySide6/plugins/platforms/qoffscreen.dll": ("qtbase", "src/plugins/platforms/offscreen"),
    "PySide6/plugins/platforms/qwindows.dll": ("qtbase", "src/plugins/platforms/windows"),
    "PySide6/plugins/styles/qmodernwindowsstyle.dll": ("qtbase", "src/plugins/styles/modernwindows"),
    "PySide6/pyside6.abi3.dll": ("pyside-setup", "sources/pyside6/libpyside"),
    "shiboken6/shiboken6.abi3.dll": ("pyside-setup", "sources/shiboken6/libshiboken"),
}

HASH = "compiled into QCryptographicHash (src/corelib/tools/qcryptographichash.cpp includes it)"
FREETYPE = ("static library linked into Qt6Gui (feature freetype, src/gui/CMakeLists.txt); the build files name it for "
            "qminimal.dll as well, which holds none of its code")
# (source archive, folder of qt_attribution.json, Id): (files, why, marks). A mark is a string; a pair (what, bytes in
# hex); or (what, source file, None) for a file that is embedded, as it is or compressed with gzip
INCLUDED = {
    # Qt6Core
    ("qtbase", "src/3rdparty/blake2", "blake2"): (["Qt6Core.dll"], HASH + "; no system libb2 is imported", []),
    ("qtbase", "src/3rdparty/double-conversion", "doubleconversion"): (
        ["Qt6Core.dll"], "compiled in unless a system library is used (src/corelib/CMakeLists.txt); none is imported",
        [("table kCachedPowers", "88021c08a0d58ffa")]),
    ("qtbase", "src/3rdparty/easing", "easing"): (
        ["Qt6Core.dll"], "src/corelib/tools/qeasingcurve.cpp includes easing.cpp", ["OutInBounce"]),
    ("qtbase", "src/3rdparty/md4", "md4"): (["Qt6Core.dll"], HASH, [("constant 6ed9eba1", "a1ebd96e")]),
    ("qtbase", "src/3rdparty/md5", "md5"): (["Qt6Core.dll"], HASH, [("constant d76aa478", "78a46ad7")]),
    ("qtbase", "src/3rdparty/pcre2", "pcre2"): (
        ["Qt6Core.dll"], "static library linked into Qt6Core for QRegularExpression (src/corelib/CMakeLists.txt)",
        ["unmatched closing parenthesis", "10.49 2026-09-28"]),
    ("qtbase", "src/3rdparty/pcre2", "pcre2-sljit"): (
        ["Qt6Core.dll"], "the just-in-time compiler of PCRE2, in the same static library",
        ["x86 64bit (little endian + unaligned)"]),
    ("qtbase", "src/3rdparty/rfc6234", "rfc6234"): (
        ["Qt6Core.dll"], HASH, [("table of SHA-512", "22ae28d7982f8a42cd65ef2391443771")]),
    ("qtbase", "src/3rdparty/sha1", "sha1"): (["Qt6Core.dll"], HASH, [("constant 5a827999", "9979825a")]),
    ("qtbase", "src/3rdparty/sha3", "sha3_endian"): (["Qt6Core.dll"], "header of the Keccak code below", []),
    ("qtbase", "src/3rdparty/sha3", "sha3_keccak"): (
        ["Qt6Core.dll"], HASH, [("round constant 800000000000808a", "8a80000000000080")]),
    ("qtbase", "src/3rdparty/siphash", "siphash"): (
        ["Qt6Core.dll"], "src/corelib/tools/qhash.cpp includes siphash.cpp",
        [("constant somepseu", "75657370656d6f73")]),
    ("qtbase", "src/3rdparty/tinycbor", "tinycbor"): (
        ["Qt6Core.dll"], "compiled into QCborStreamReader and QCborStreamWriter (src/corelib/CMakeLists.txt)",
        ["unexpected 'break' byte"]),
    ("qtbase", "src/3rdparty/zlib", "zlib"): (
        ["Qt6Core.dll"], "bundled copy inside Qt6Core, which exports it as z_*; Qt6Gui, Qt6Svg and qtiff import it from "
                         "there", ["incorrect data check", "z_inflateInit2_"]),
    ("qtbase", "src/corelib/mimetypes/3rdparty", "tika-mimetypes"): (
        ["Qt6Core.dll"], "the built-in MIME database (feature mimetype-database), embedded with gzip",
        [("tika-mimetypes.xml", "src/corelib/mimetypes/3rdparty/tika-mimetypes.xml", None)]),
    ("qtbase", "src/corelib/text", "unicode-character-database"): (
        ["Qt6Core.dll"], "qunicodetables.cpp is always compiled into Qt6Core. The entry calls the licence 'Unicode "
                         "License Agreement (2016)' but gives the identifier Unicode-3.0, as the source files do; the text "
                         "is that of Unicode-3.0", []),
    ("qtbase", "src/corelib/text", "unicode-cldr"): (
        ["Qt6Core.dll"], "locale, calendar and time zone tables, always compiled into Qt6Core",
        ["W. Europe Standard Time"]),
    # Qt6Gui
    ("qtbase", "src/3rdparty/D3D12MemoryAllocator", "d3d12memoryallocator"): (
        ["Qt6Gui.dll"], "compiled in on Windows (src/gui/CMakeLists.txt, CONDITION WIN32)", ["D3D12 Memory Allocator: %s"]),
    ("qtbase", "src/3rdparty/VulkanMemoryAllocator", "vulkanmemoryallocator"): (
        ["Qt6Gui.dll"], "src/gui/rhi/qrhivulkan.cpp compiles it (VMA_IMPLEMENTATION); feature vulkan is on: Qt6Gui exports "
                        "QVulkanDeviceFunctions", ["TotalBytes", "UnusedRanges"]),
    ("qtbase", "src/3rdparty/emoji-segmenter", "emoji-segmenter"): (
        ["Qt6Gui.dll"], "src/gui/text/qtextengine.cpp includes emoji_presentation_scanner.c (feature emojisegmenter)",
        ["qt.text.emojisegmenter"]),
    ("qtbase", "src/3rdparty/freetype", "freetype"): (["Qt6Gui.dll"], FREETYPE, ["autofitter", "postscript-cmaps"]),
    ("qtbase", "src/3rdparty/freetype", "freetype-bdf"): (
        ["Qt6Gui.dll"], "part of that FreeType library (src/bdf/bdf.c)", ["SETWIDTH_NAME"]),
    ("qtbase", "src/3rdparty/freetype", "freetype-pcf"): (
        ["Qt6Gui.dll"], "part of that FreeType library (src/pcf/pcf.c)", ["AVERAGE_WIDTH"]),
    ("qtbase", "src/3rdparty/harfbuzz-ng", "harfbuzz-ng"): (
        ["Qt6Gui.dll"], "static library linked into Qt6Gui (feature harfbuzz; on Windows the bundled copy by default)",
        ["HB_SHAPER_LIST"]),
    ("qtbase", "src/3rdparty/icc", "icc-srgb-color-profile"): (
        ["Qt6Gui.dll"], "resource for PDF/A (feature pdf)", [("sRGB2014.icc", "src/3rdparty/icc/sRGB2014.icc", None)]),
    ("qtbase", "src/3rdparty/libpng", "libpng"): (
        ["Qt6Gui.dll"], "static library linked into Qt6Gui (feature png): PNG is built in, there is no qpng plugin",
        ["libpng warning: %s", "Potential overflow in png_zalloc"]),
    ("qtbase", "src/3rdparty/md4c", "md4c"): (
        ["Qt6Gui.dll"], "compiled in for the Markdown reader (src/gui/CMakeLists.txt)", ["md4c"]),
    ("qtbase", "src/gui/opengl", "opengl-headers"): (
        ["Qt6Gui.dll"], "header with constants and types, used by the OpenGL classes of Qt6Gui", ["glActiveTexture"]),
    ("qtbase", "src/gui/opengl", "opengl-es2-headers"): (["Qt6Gui.dll"], "as the entry above", []),
    ("qtbase", "src/gui/painting", "grayraster"): (["Qt6Gui.dll"], "qgrayraster.c is always compiled into Qt6Gui", []),
    ("qtbase", "src/gui/painting", "smooth-scaling-algorithm"): (
        ["Qt6Gui.dll"], "qimagescale.cpp is always compiled into Qt6Gui", []),
    ("qtbase", "src/gui/painting", "xserverhelper"): (["Qt6Gui.dll"], "in qregion.cpp, always compiled into Qt6Gui", []),
    ("qtbase", "src/gui/rhi", "rhi-miniengine-d3d12-mipmap"): (
        ["Qt6Gui.dll"], "compiled shader in the Direct 3D 12 backend (cs_mipmap_p.h, CONDITION WIN32)", ["SrcMipLevel"]),
    ("qtbase", "src/gui/text", "aglfn"): (
        ["Qt6Gui.dll"], "qfontsubset.cpp includes qfontsubset_agl.cpp. Its glyph names are not in the file (nothing calls "
                        "QFontSubset::glyphName any more); included because source and entry name it", []),
    ("qtbase", "src/gui/util", "xsvg"): (
        ["Qt6Gui.dll"], "pathArc in qguisvg.cpp; Qt6Svg imports the path parser from Qt6Gui and has no copy (see below)",
        ["?pathArc@QGuiSvg@@"]),
    ("qtbase", "src/gui/vulkan", "vulkan-xml-spec"): (
        ["Qt6Gui.dll"], "QVulkanFunctions is generated from vk.xml (feature vulkan)",
        ["?vkCmdDraw@QVulkanDeviceFunctions@@"]),
    ("qtbase", "util/gradientgen", "webgradients"): (
        ["Qt6Gui.dll"], "the presets of QGradient, generated from webgradients.css (qbrush.cpp)", ["WarmFlame"]),
    # plugins
    ("qtbase", "src/3rdparty/libjpeg", "libjpeg"): (
        ["qjpeg.dll", "qtiff.dll"], "static library, linked into the JPEG plugin and, for JPEG inside TIFF (tif_jpeg.c, "
                                    "JPEG_SUPPORT), into the TIFF plugin", ["The libjpeg-turbo Project"]),
    ("qtbase", "src/3rdparty/wintab", "wintab"): (
        ["qwindows.dll"], "headers used by qwindowstabletsupport.cpp (feature tabletevent)", ["WTPacketsGet"]),
    ("qtimageformats", "src/3rdparty/libtiff", "libtiff"): (
        ["qtiff.dll"], "compiled into the TIFF plugin; no system libtiff is imported",
        ["LIBTIFF_STRILE_ARRAY_MAX_RESIZE_COUNT"]),
    ("qtimageformats", "src/3rdparty/libwebp", "libwebp"): (
        ["qwebp.dll"], "compiled into the WebP plugin; no system libwebp is imported", ["cannot parse partitions"]),
    # shiboken6
    ("pyside-setup", "sources/shiboken6/libshiboken", "python"): (
        ["shiboken6.abi3.dll"], "bufferprocs_py37.cpp, copied from CPython; compiled in for the limited API below 3.11, "
                                "and the wheel is built for 3.10. Same licence text as the next entry: one section for "
                                "both", []),
    ("pyside-setup", "sources/shiboken6/shibokenmodule/files.dir/shibokensupport/signature", "python"): (
        ["shiboken6.abi3.dll"], "Python modules of the signature extension, embedded in the library", ["shibokensupport"]),
}
NO_SECTION = {("pyside-setup", "sources/shiboken6/libshiboken", "python")}     # its text is in the section of another entry

# (source archive, folder or start of it, Id or None for all): why it is in no shipped file
LINUX, APPLE = "Linux and other Unix systems only: ", "Apple systems only: "
OMITTED = {
    ("qtbase", "cmake/3rdparty/", None): "part of the build system",
    ("qtbase", "src/3rdparty/android", None): "Android only (platform plugin and style)",
    ("qtbase", "src/3rdparty/gradle", None): "Android only (packaging tool)",
    ("qtbase", "src/3rdparty/forkfd", None): "Unix only: src/corelib/CMakeLists.txt, CONDITION QT_FEATURE_process AND UNIX",
    ("qtbase", "src/3rdparty/freetype", "freetype-zlib"):
        "not compiled: Qt builds FreeType with FT_CONFIG_OPTION_SYSTEM_ZLIB (src/3rdparty/freetype/CMakeLists.txt), so "
        "ftgzip.c uses the zlib of Qt6Core (included above); Qt6Gui imports z_inflate and has no zlib messages",
    ("qtbase", "src/3rdparty/libpsl", None):
        "used by Qt Network (src/network/CMakeLists.txt); Qt6Network.dll is not shipped",
    ("qtbase", "src/3rdparty/pixman", None):
        "assembler for ARM NEON on Unix (src/gui/CMakeLists.txt: QT_FEATURE_neon AND UNIX); this is Windows on x64",
    ("qtbase", "src/3rdparty/sqlite", None):
        "used by the SQLite driver of Qt SQL; neither Qt6Sql.dll nor the plugin is shipped",
    ("qtbase", "src/3rdparty/wasm", None): "WebAssembly only",
    ("qtbase", "src/3rdparty/wayland/", None): LINUX + "Wayland platform plugin and compositor",
    ("qtbase", "src/3rdparty/xcb", None): LINUX + "XCB platform plugin",
    ("qtbase", "src/corelib/global", "tlexpected"):
        "header-only template that no source file of the shipped modules includes (qexpected_p.h)",
    ("qtbase", "src/corelib/kernel", "qeventdispatcher_cf"): APPLE + "src/corelib/CMakeLists.txt, CONDITION APPLE",
    ("qtbase", "src/dbus", None): "used by Qt D-Bus; Qt6DBus.dll is not shipped, and Qt6Gui uses D-Bus on Unix only",
    ("qtbase", "src/plugins/platforms/cocoa", None): APPLE + "macOS platform plugin",
    ("qtbase", "src/testinternal/", None): "part of the build system's own tests",
    ("qtbase", "src/testlib/", None):
        "used by Qt Test; Qt6Test.dll is not shipped (qsimd.cpp of Qt6Core includes the Valgrind header on Linux only)",
    ("qtbase", "tests/", None): "test data",
    ("pyside-setup", "examples/", None): "examples; they are not in the wheels that the installation uses",
}
# strings that a shipped file must not have if the decision is right
ABSENT = {"freetype-zlib": ("Qt6Gui.dll", "incorrect data check"), "sqlite": (None, "SQLite format 3")}
NOTES = """\
- **XSVG in Qt SVG**: `src/svg/REUSE.toml` and `licenseRule.json` of qtsvg still say that `qsvghandler.cpp` holds code from
  XSVG and that its `qt_attribution.json` is missing. In 6.12.1 that code is in Qt GUI (`src/gui/util/qguisvg.cpp`):
  `qsvghandler.cpp` has no arc code any more, and Qt6Svg.dll imports `QGuiSvg::parsePath` from Qt6Gui.dll. The licence is in
  the section XSVG. (The page <https://doc.qt.io/qt-6/licenses-used-in-qt.html> does not list XSVG at all.)
- **IAccessible2**: `src/3rdparty/iaccessible2` of qtbase holds only a `REUSE.toml`, no code; `qwindows` uses UI Automation.
- **ICU**: Qt6Core.dll imports `icuuc.dll` from Windows' own folder System32; it is not in the installation.
- **Zstandard, OpenSSL, libb2**: libraries that Qt6Core can use; this build does not (it imports none of them and holds no
  data compressed with zstd)."""


def roots(sources: pathlib.Path) -> dict:
    """{source archive: (its folder, its version)}"""
    out = {}
    for m in MODULES:
        name = f"{m}-everywhere-src-*"
        found = [d for d in [*sources.glob(name), *sources.glob("*/" + name)] if d.is_dir()]
        if len(found) != 1:
            raise SystemExit(f"{sources}: expected one unpacked folder {name}, found {len(found)}.")
        version = found[0].name.rpartition("-")[2]
        conf = found[0] / ".cmake.conf"
        if conf.exists() and f'QT_REPO_MODULE_VERSION "{version}"' not in conf.read_text(encoding="utf-8"):
            raise SystemExit(f"{conf} does not say version {version}.")
        out[m] = (found[0], version)
    if len({v for _, v in out.values()}) != 1:
        raise SystemExit("The archives are of different versions: " + ", ".join(f"{m} {v}" for m, (_, v) in out.items()))
    return out


def attributions(where: dict) -> list:
    """Every entry of every qt_attribution.json: (source archive, folder, entry)"""
    out = []
    for m, (root, _) in where.items():
        for f in sorted(root.rglob("qt_attribution.json")):
            data = json.loads(f.read_text(encoding="utf-8"), strict=False)     # strict: Qt has line breaks in strings
            out += [(m, f.parent.relative_to(root).as_posix(), e) for e in (data if isinstance(data, list) else [data])]
    return out


def decision(m: str, folder: str, ident: str) -> tuple:
    """(True, key of INCLUDED) or (False, key of OMITTED); stops when there is none or more than one"""
    keys = [(True, k) for k in INCLUDED if k == (m, folder, ident)]
    keys += [(False, k) for k in OMITTED if k[0] == m and k[2] in (None, ident)
             and (folder.startswith(k[1]) if k[1].endswith("/") else folder == k[1])]
    if len(keys) != 1:
        raise SystemExit(f"{m}, {folder}/qt_attribution.json, Id {ident}: {len(keys)} decisions in INCLUDED and OMITTED "
                         "(look where the build files of Qt compile it in, then add one).")
    return keys[0]


def full_path(name: str) -> str:
    """The place of a shipped file, from its name"""
    return next(p for p in SHIPPED if p.rpartition("/")[2] == name)


def plain(text: str) -> str:
    """For comparing copyright lines: lower case, letters and digits only"""
    return " ".join(re.findall(r"[^\W_]+", re.sub(r"\(c\)|\u00a9", " ", text.lower())))


def as_list(value) -> list:
    return value if isinstance(value, list) else [value] if value else []


def licence_text(root: pathlib.Path, folder: str, e: dict) -> tuple:
    """(paths of the licence files in the archive, whether lines of the entry were added, text). The files are those the
    entry names, else those of its SPDX identifiers in LICENSES/. The copyright lines of the entry (Copyright,
    CopyrightFile) that the text lacks go before it; the text itself is not changed."""
    files = as_list(e.get("LicenseFiles")) or as_list(e.get("LicenseFile"))
    paths = [posixpath.normpath(posixpath.join(folder, f)) for f in files]
    paths = paths or [f"LICENSES/{i}.txt" for i in re.split(r" (?:AND|OR) ", e["LicenseId"])]
    texts = [(root / p).read_text(encoding="utf-8").strip("\n") for p in paths]
    known = plain("\n".join(texts))
    lines = [x for c in as_list(e.get("Copyright")) for x in c.split("\n")]
    if e.get("CopyrightFile"):
        lines += (root / folder / e["CopyrightFile"]).read_text(encoding="utf-8").strip().split("\n")
    lines = [x for x in lines if plain(x) not in known]
    return paths, bool(lines), "\n\n".join((["\n".join(lines)] if lines else []) + texts)


def section(where: dict, m: str, folder: str, e: dict, files: list) -> str:
    root, version = where[m]
    product, address = MODULES[m]
    paths, added, text = licence_text(root, folder, e)
    source = ", ".join(address.format(p, version) for p in paths)
    if added:
        source += "; copyright lines from " + address.format(f"{folder}/qt_attribution.json", version)
        if e.get("CopyrightFile"):
            source += " and " + address.format(f"{folder}/{e['CopyrightFile']}", version)
    title = " ".join(x for x in (e["Name"], e.get("Version"), f"(in {product} {version})") if x)
    places = ", ".join("runtime\\Lib\\site-packages\\" + full_path(f).replace("/", "\\") for f in files)
    licence = e["License"] + (f" ({e['LicenseId']})" if e.get("LicenseId") else "")
    return f"{RULE}\n{title}\nFiles: {places}\nLicence: {licence}\nText from: {source}\n{RULE}\n{text}\n"


def holds(data: bytes, mark, root: pathlib.Path) -> bool:
    """Whether a shipped file holds a mark of INCLUDED"""
    if isinstance(mark, str):
        return mark.encode() in data
    if len(mark) == 2:
        return bytes.fromhex(mark[1]) in data
    wanted = (root / mark[1]).read_bytes()
    if wanted in data:
        return True
    lines = wanted.replace(b"\r\n", b"\n")
    for start in re.finditer(rb"\x1f\x8b\x08", data):
        try:
            if zlib.decompressobj(47).decompress(data[start.start():]).replace(b"\r\n", b"\n") == lines:
                return True
        except zlib.error:
            pass
    return False


def marks(site: pathlib.Path, root: pathlib.Path, files: list, wanted: list) -> str:
    out = []
    for mark in wanted:
        name = f"`{mark}`" if isinstance(mark, str) else mark[0]
        lacking = [f for f in files if not holds((site / full_path(f)).read_bytes(), mark, root)]
        if lacking:
            raise SystemExit(f"{name} is not in {', '.join(lacking)}: check the decision, then the mark, in INCLUDED.")
        out.append(name)
    return ", ".join(out) or "-"


def absent(site: pathlib.Path, ident: str) -> str:
    """For an omitted entry in ABSENT: that its string is indeed in no shipped file (or not in the one named)"""
    if ident not in ABSENT:
        return "-"
    name, text = ABSENT[ident]
    for path in [full_path(name)] if name else SHIPPED:
        if text.encode() in (site / path).read_bytes():
            raise SystemExit(f"{path} holds {text!r}: the code of {ident} may be in it, see OMITTED.")
    return f"no `{text}` in {name or 'any file'}"


def own_licences(root: pathlib.Path, folder: str) -> str:
    """The licences of Qt's own source files of a shipped file, from their SPDX headers. Stops at a file that is offered
    under no other free licence than the GPL."""
    counts = {}
    for f in (root / folder).rglob("*"):
        if f.suffix not in (".c", ".cc", ".cpp", ".h", ".mm") or "doc" in f.relative_to(root / folder).parts:
            continue
        found = re.search(r"SPDX-License-Identifier: *([^*\n]+)", f.read_text(encoding="utf-8", errors="replace"))
        name = found.group(1).strip() if found else "no identifier"
        free = [x for x in name.split(" OR ") if x != "LicenseRef-Qt-Commercial"]
        if all(x.startswith("GPL") for x in free):
            raise SystemExit(f"{f} is under the GPL only: {name}")
        name = "LGPL-3.0-only (or GPL, commercial)" if "LGPL-3.0-only" in free else name
        counts[name] = counts.get(name, 0) + 1
    return "; ".join(f"{n} {name}" for name, n in sorted(counts.items(), key=lambda c: -c[1]))


def file_version(data: bytes) -> str:
    """The first three numbers of the version of a DLL"""
    i = data.find(b"\xbd\x04\xef\xfe")
    ms, ls = struct.unpack_from("<II", data, i + 8)
    return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}"


def cell(text) -> str:
    return str(text or "").replace("|", "\\|").replace("\n", " ")


def build(where: dict, site: pathlib.Path) -> tuple:
    """(the sections, the table), after all checks"""
    version = where["qtbase"][1]
    there = {f.relative_to(site).as_posix() for p in ("PySide6", "shiboken6") for f in (site / p).rglob("*.dll")}
    if there != set(SHIPPED):
        raise SystemExit("SHIPPED and the stage differ:\n  " + "\n  ".join(sorted(there ^ set(SHIPPED))))
    got = file_version((site / "PySide6/Qt6Core.dll").read_bytes())
    if got != version:
        raise SystemExit(f"The stage has Qt {got}, the source archives are {version}.")
    sections, rows, used = [], [], set()
    entries = attributions(where)
    for m, folder, e in entries:
        yes, key = decision(m, folder, e["Id"])
        used.add(key)
        root = where[m][0]
        if yes:
            files, why, wanted = INCLUDED[key]
            seen = marks(site, root, files, wanted)
            if key not in NO_SECTION:
                sections.append(section(where, m, folder, e, files))
        else:
            files, why, seen = [], OMITTED[key], absent(site, e["Id"])
        rows.append([e["Name"], e.get("Version"), e.get("LicenseId") or e["License"], f"{m}: `{folder}`", ", ".join(files),
                     "yes" if yes else "no", why, seen])
    stale = [k for k in [*INCLUDED, *OMITTED] if k not in used]
    if stale:
        raise SystemExit("Decisions without an entry (remove them):\n  " + "\n  ".join(map(str, stale)))
    included = sum(r[5] == "yes" for r in rows)
    head = f"""\
# Third-party code in the Qt and PySide6 files of the installation

Generated by `installer/qt_attributions.py`; change the decisions there, not here. Qt {version} and PySide6 {version}: the
source archives of `installer/sources.lock`, compared with the files of a stage. The licence texts of the included entries
are in `installer/third_party_native.txt`.

The rule: an entry is included when the build files of Qt compile its code into a file that is shipped, also when only a
header is used or the linker may have dropped it; it is left out only when they do not. "Seen in the file" names a string or
table of that code that was found in the shipped file ("-": there is none that would tell).

## Shipped files

| File | Source archive | Source folder | Source files by licence (SPDX headers, without documentation) |
|---|---|---|---|
"""
    table = "".join(f"| {p} | {m} | `{d}` | {cell(own_licences(where[m][0], d))} |\n" for p, (m, d) in SHIPPED.items())
    body = f"""
Identifiers other than the LGPL belong to entries of the next table (the Unicode data, FreeType's rasterizer, tl::expected
and others) or to files that are not compiled into the Windows library. No source folder has a file that is offered under
the GPL only.

## Entries of the qt_attribution.json files

{len(rows)} entries, {included} included, {len(rows) - included} left out.

| Name | Version | Licence | Where | File | Included | Why | Seen in the file |
|---|---|---|---|---|---|---|---|
"""
    lines = "".join("| " + " | ".join(cell(c) for c in r) + " |\n" for r in rows)
    return sections, f"{head}{table}{body}{lines}\n## Looked at besides\n\n{NOTES}\n"


def write(path: pathlib.Path, text: str) -> None:
    """With the line ends that the checkout already has"""
    crlf = b"\r\n" in NATIVE.read_bytes()
    path.write_text(text, encoding="utf-8", newline="\r\n" if crlf else "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Licence texts of the third-party code inside Qt (see the docstring).")
    ap.add_argument("--sources", type=pathlib.Path, required=True, help="folder with the unpacked source archives")
    ap.add_argument("--stage", type=pathlib.Path, required=True, help="the stage of build_installer.py --stage-only")
    args = ap.parse_args(argv)
    sections, table = build(roots(args.sources), args.stage / "runtime/Lib/site-packages")
    text = NATIVE.read_text(encoding="utf-8")
    old = GENERATED.search(text)
    write(NATIVE, (text[:old.start()] if old else text).rstrip("\n") + "\n\n" + "\n".join(sections))
    write(TABLE, table)
    print(f"{NATIVE.name}: {len(sections)} sections; {TABLE.name} written")


if __name__ == "__main__":
    main()
