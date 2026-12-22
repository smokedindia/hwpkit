"""hwpx_edit.py and engine selection, on a synthetic document (no real files in the repo)."""
import hashlib
import io
import os
import struct
import subprocess
import sys
import tempfile
import unicodedata
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import engine_java  # noqa: E402
import engine_rhwp  # noqa: E402
import hancom_export as he  # noqa: E402

NS = ('xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" '
      'xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core"')


def cell(r, c, text):
    return (f'<hp:tc name=""><hp:subList id=""><hp:p id="0" paraPrIDRef="{r}" styleIDRef="0"><hp:run charPrIDRef="1">'
            f'<hp:t>{text}</hp:t></hp:run></hp:p></hp:subList><hp:cellAddr colAddr="{c}" rowAddr="{r}"/>'
            '<hp:cellSpan colSpan="1" rowSpan="1"/><hp:cellSz width="9000" height="1000"/></hp:tc>')


SECTION = (f'<?xml version="1.0" encoding="UTF-8"?><hs:sec {NS}><hp:p id="0" paraPrIDRef="0" styleIDRef="0">'
           '<hp:run charPrIDRef="0"><hp:t>가나다 연구 가나다</hp:t></hp:run></hp:p>'
           '<hp:p id="0" paraPrIDRef="0" styleIDRef="0"><hp:run charPrIDRef="0">'
           '<hp:tbl id="5" zOrder="0" rowCnt="2" colCnt="2"><hp:sz width="18000" height="2000"/>'
           + "".join(f"<hp:tr>{cell(r, 0, f'r{r}')}{cell(r, 1, '값')}</hp:tr>" for r in (0, 1))
           + '</hp:tbl><hp:t/></hp:run></hp:p></hs:sec>')


def png(w, h):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress((b"\0" + b"\x80" * w) * h)) + chunk(b"IEND", b""))


class Edit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "한글 폴더 (1)"
        self.dir.mkdir()
        self.src = self.dir / "원본.hwpx"
        with zipfile.ZipFile(self.src, "w") as z:
            z.writestr("mimetype", "application/hwp+zip")
            z.writestr("Contents/content.hpf", '<opf:package xmlns:opf="http://www.idpf.org/2007/opf/"><opf:manifest></opf:manifest></opf:package>')
            z.writestr("Contents/section0.xml", SECTION)
            z.writestr("settings.xml", "<a/>")

    def run_edit(self, *args, ok=True):
        # An old Korean console encoding, as on Windows without UTF-8 mode.
        env = {**os.environ, "PYTHONIOENCODING": "cp949"}
        r = subprocess.run([sys.executable, str(ROOT / "hwpx_edit.py"), *map(str, args)],
                           capture_output=True, encoding="utf-8", env=env)
        self.assertEqual(r.returncode == 0, ok, r.stderr)
        return r.stdout + r.stderr

    def section(self, path):
        with zipfile.ZipFile(path) as z:
            return z.read("Contents/section0.xml").decode("utf-8")

    def test_highlight_round_trip_and_untouched_parts(self):
        a, b = self.dir / "a.hwpx", self.dir / "b.hwpx"
        self.run_edit("highlight", self.src, a, "--find", unicodedata.normalize("NFD", "가나다"))
        self.assertEqual(self.section(a).count('<hp:markpenBegin color="#FFFF99"/>가나다<hp:markpenEnd/>'), 2)
        with zipfile.ZipFile(self.src) as x, zipfile.ZipFile(a) as y:
            self.assertEqual(x.namelist(), y.namelist())
            self.assertEqual(x.read("settings.xml"), y.read("settings.xml"))
        self.run_edit("unhighlight", a, b)
        self.assertEqual(self.section(b), SECTION)

    def test_nth(self):
        a = self.dir / "a.hwpx"
        self.run_edit("highlight", self.src, a, "--find", "가나다", "--nth", 1, "--color", "00ff00")
        self.assertIn('연구 <hp:markpenBegin color="#00FF00"/>가나다', self.section(a))
        self.assertEqual(self.section(a).count("markpenBegin"), 1)

    def test_rows_cells_and_pictures(self):
        img = self.dir / "사진.png"
        img.write_bytes(png(40, 20))
        p = [self.dir / f"{i}.hwpx" for i in range(5)]
        self.run_edit("copy-rows", self.src, p[0], "--table", 0, "--rows", "0-1", "--heights", "5", "10")
        self.run_edit("set-cell", p[0], p[1], "--table", 0, "--row", 2, "--col", 0, "--text", "A & B")
        self.run_edit("add-pic", p[1], p[2], "--table", 0, "--row", 3, "--col", 0, "--image", img, "--width", 20,
                      "--style-from", "0,0")
        s = self.section(p[2])
        self.assertIn('rowCnt="4"', s)
        self.assertIn("A &amp; B", s)
        self.assertIn("0:", self.run_edit("pics", p[2]))
        self.assertIn("20.0 x 10.0 mm  inline", self.run_edit("pics", p[2]))
        self.run_edit("set-pic", p[2], p[3], "--pic", 0, "--x", 5, ok=False)
        self.run_edit("set-pic", p[2], p[3], "--pic", 0, "--width", 30, "--inline", "no", "--x", 5, "--y", -2)
        self.assertIn("30.0 x 15.0 mm  floating  x=5.0 y=-2.0", self.run_edit("pics", p[3]))

    def test_refusals(self):
        before = self.src.read_bytes()
        self.run_edit("highlight", self.src, self.src, "--find", "가나다", ok=False)
        self.assertEqual(self.src.read_bytes(), before)
        out = self.dir / "x.hwpx"
        self.run_edit("highlight", self.src, out, "--find", "없음", ok=False)
        self.assertFalse(out.exists())
        old = self.dir / "old.hwp"
        old.write_bytes(he.OLE_MAGIC)
        self.assertIn("convert .hwp", self.run_edit("pics", old, ok=False))


class Engines(unittest.TestCase):
    def order(self, src, fmt, java, rhwp, hancom, engine="auto"):
        with mock.patch.object(engine_java, "available", lambda: java), \
             mock.patch.object(engine_rhwp, "available", lambda: rhwp), \
             mock.patch.object(he, "hancom_installed", lambda: hancom):
            return he.engines(Path(src), fmt, engine)

    def test_order(self):
        self.assertEqual(self.order("a.hwp", "hwpx", True, True, True), ["java", "rhwp", "hancom"])
        self.assertEqual(self.order("a.hwp", "hwpx", False, True, False), ["rhwp"])
        self.assertEqual(self.order("a.hwp", "pdf", True, True, True), ["hancom"])
        self.assertEqual(self.order("a.hwpx", "pdf", False, True, False), ["rhwp"])

    def test_nothing_installed(self):
        for fmt in ("hwpx", "pdf", "docx"):
            with self.assertRaises(he.HwpkitError) as cm:
                self.order("a.hwp", fmt, False, False, False)
            self.assertEqual(cm.exception.code, "env")

    def test_docx_needs_hancom_even_with_rhwp(self):
        with self.assertRaises(he.HwpkitError):
            self.order("a.hwp", "docx", True, True, False)

    def test_malformed_java_output_is_a_failure(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.hwpx"
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("Contents/header.xml", '<a b="\x02"/>')
            with self.assertRaises(engine_java.JavaEngineError):
                engine_java._check_xml(p)


class RhwpInstall(unittest.TestCase):
    def test_assets(self):
        self.assertEqual(engine_rhwp.asset("Windows", "AMD64"), "windows-x86_64.zip")
        self.assertEqual(engine_rhwp.asset("Darwin", "arm64"), "macos-aarch64.tar.gz")
        with self.assertRaises(engine_rhwp.RhwpError):
            engine_rhwp.asset("Windows", "x86")

    def test_wrong_checksum_installs_nothing(self):
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(engine_rhwp, "HOME_DIR", Path(d) / "rhwp"), \
             mock.patch.object(engine_rhwp, "_download", lambda url: b"tampered"):
            with self.assertRaises(engine_rhwp.RhwpError) as cm:
                engine_rhwp.install()
            self.assertIn(hashlib.sha256(b"tampered").hexdigest(), str(cm.exception))
            self.assertEqual(list(Path(d).iterdir()), [])

    def test_archive_cannot_escape(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("top/../../evil", "x")
        with self.assertRaises(engine_rhwp.RhwpError):
            list(engine_rhwp._files("a.zip", buf.getvalue()))

    @unittest.skipUnless(engine_rhwp.available(), "rhwp not installed")
    def test_installed_rhwp_runs_and_rejects_garbage(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = Path(d) / "한글.hwp", Path(d) / "out.pdf"
            src.write_bytes(he.OLE_MAGIC + b"\0" * 600)
            with self.assertRaises(engine_rhwp.RhwpError):
                engine_rhwp.convert(src, out)
            self.assertEqual([p.name for p in Path(d).iterdir()], ["한글.hwp"])


if __name__ == "__main__":
    unittest.main()
