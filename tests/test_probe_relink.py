"""Правка пути в записи Sources архива .a3d (tools/probe_rename_relink.py): только эксперимент, без КОМПАС."""

from __future__ import annotations

import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path

from tests.test_refs_scan import write_a3d

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("probe_rename_relink", ROOT / "tools" / "probe_rename_relink.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class SourcesRewriteTests(unittest.TestCase):
    def test_rewrite_keeps_other_entries_bytewise(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            raw = (ROOT / "tests" / "data" / "a13" / "sources.bin").read_bytes()
            src = tmp / "a.a3d"
            with zipfile.ZipFile(src, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("FileInfo", b"info")
                zf.writestr("Sources", raw)
                zf.writestr("Contents", b"\x00\x01binary \x00".replace(b" ", b""))
            dst = tmp / "b.a3d"
            n = probe.rewrite_sources(src, dst, "Внутри.m3d", "Снаружи новая.m3d")
            self.assertEqual(n, 1)
            self.assertEqual(probe.unchanged_entries(src, dst), [])
            from mkga.vcs.refs import read_assembly_refs
            self.assertEqual(read_assembly_refs(dst), ["..\\outside\\Покупная.m3d", "Снаружи новая.m3d", "Пропадёт.m3d"])
            with zipfile.ZipFile(dst) as zf:
                self.assertTrue(zf.read("Sources").startswith(raw[:2]))   # метка порядка байт сохранена (на v25 \xfe\xff)
            self.assertIn("Sources", probe.find_path_everywhere(src, "Внутри.m3d"))

    def test_no_match_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = write_a3d(Path(tmp) / "a.a3d", ["x.m3d"])
            self.assertEqual(probe.rewrite_sources(src, Path(tmp) / "b.a3d", "нет.m3d", "y.m3d"), 0)


if __name__ == "__main__":
    unittest.main()
