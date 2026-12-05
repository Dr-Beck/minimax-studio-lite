"""Focused contract checks, runnable under the repository QA supervisor."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from studio.motion import load_catalog, resolve_timeline, save_timeline


class MotionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "assets").mkdir()
        (self.root / "assets" / "multi.glb").write_bytes(b"test fixture, not an animation")
        self.catalog = {"schema_version": 1, "pack": {"id": "p", "license": "fixture"}, "clips": [
            {"id": "walk", "file": "assets/multi.glb", "animation": "Walk", "aliases": {"ru": ["идёт вперёд"], "en": ["walk"]}, "metadata": {"category": "walk"}},
            {"id": "sit", "file": "assets/multi.glb", "animation": "Sit", "aliases": {"ru": ["села"]}},
            {"id": "missing", "file": "assets/missing.glb", "aliases": {"ru": ["сальто"]}}
        ]}
        self.write_catalog()

    def write_catalog(self):
        (self.root / "catalog.json").write_text(json.dumps(self.catalog, ensure_ascii=False), encoding="utf-8")

    def test_order_missing_unknown_and_explicit_timing(self):
        catalog = load_catalog(self.root)
        self.assertEqual(catalog["clips"][0]["metadata"]["category"], "walk")
        result = resolve_timeline(catalog, "ИДЕТ ВПЕРЕД, затем села; сальто; полетела")
        self.assertEqual([x["status"] for x in result["segments"]], ["resolved", "resolved", "missing_file", "unresolved"])
        self.assertEqual([x.get("animation") for x in result["segments"][:2]], ["Walk", "Sit"])
        self.assertEqual(result["segments"][0]["file"], "assets/multi.glb")
        result = resolve_timeline(catalog, [{"text": "вручную", "clip_id": "sit", "start": 1.5, "duration": 2}, {"clip_id": "unknown"}])
        self.assertEqual(result["segments"][0]["start"], 1.5)
        self.assertEqual(result["segments"][0]["duration"], 2)
        self.assertEqual(result["segments"][1]["requested_clip_id"], "unknown")
        self.assertEqual(result["segments"][1]["status"], "unresolved")
        dest = self.root / "timeline.json"
        save_timeline(result, dest)
        self.assertEqual(json.loads(dest.read_text(encoding="utf-8")), result)

    def test_ambiguous_and_path_escape(self):
        self.catalog["clips"][1]["aliases"]["ru"].append("идет вперед")
        self.write_catalog()
        segment = resolve_timeline(load_catalog(self.root), "идёт вперёд")["segments"][0]
        self.assertEqual(segment["status"], "ambiguous")
        self.assertEqual(segment["candidates"], ["walk", "sit"])
        self.catalog["clips"][0]["file"] = "../outside.glb"
        self.write_catalog()
        with self.assertRaises(ValueError):
            load_catalog(self.root)

    def test_cli_exports(self):
        output = self.root / "output.json"
        subprocess.run([sys.executable, "-B", "-m", "studio.motion", str(self.root), str(output), "--text", "села"], check=True, stdout=subprocess.PIPE, encoding="utf-8")
        self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["segments"][0]["clip_id"], "sit")

    def test_sequential_timing_and_explicit_restart(self):
        self.catalog["clips"][0]["duration"] = 1.25
        self.catalog["clips"][1]["duration"] = 2
        self.write_catalog()
        timeline = resolve_timeline(load_catalog(self.root), [
            "идет вперед", "села", "неизвестно", "села",
            {"clip_id": "walk", "start": 10, "duration": 3}, "села",
        ])
        segments = timeline["segments"]
        self.assertEqual([(x.get("start"), x.get("duration")) for x in segments],
                         [(0, 1.25), (1.25, 2), (3.25, None), (None, 2), (10, 3), (13, 2)])
        self.assertEqual(segments[2]["status"], "unresolved")
        self.catalog["clips"][0]["duration"] = -1
        self.write_catalog()
        with self.assertRaises(ValueError):
            load_catalog(self.root)


if __name__ == "__main__":
    unittest.main()
