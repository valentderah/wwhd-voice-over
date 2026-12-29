"""Validate manifest.json and catalogue-entry.json against ZeldaWWHDMods rules."""
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import build  # noqa: E402


class ManifestAndCatalogue(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((build.MOD / "manifest.json").read_text(encoding="utf-8"))
        self.entry = json.loads((build.MOD / "catalogue-entry.json").read_text(encoding="utf-8"))

    def test_required_files_exist(self):
        for rel in ("manifest.json", "catalogue-entry.json", "README.md", "LICENSE", "src/mod.c", "src/voice_core.h"):
            self.assertTrue((build.MOD / rel).is_file(), f"missing {rel}")

    def test_manifest_fields(self):
        m = self.manifest
        self.assertEqual(m["format_version"], 1)
        self.assertRegex(m["id"], r"^[a-z0-9][a-z0-9_-]{0,63}$")
        self.assertRegex(m["version"], r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
        self.assertEqual(m["game_id"], "wwhd")
        mgr = tuple(int(p) for p in m["minimum_manager_version"].split("."))
        self.assertGreaterEqual(mgr, (1, 5, 0))
        self.assertEqual(m["kind"], "guest")
        self.assertEqual(m["guest"]["api_version"], 1)
        self.assertEqual(m["guest"]["elf"], "mod.elf")
        self.assertTrue(any(s.get("type") == "build_guest_mod" for s in m["setup"]))

    def test_catalogue_matches_manifest(self):
        m, e = self.manifest, self.entry
        for key in ("id", "name", "description", "version", "kind", "setup"):
            self.assertEqual(m.get(key), e.get(key), f"mismatch on {key}")
        self.assertEqual([m["author"]], e["authors"])
        self.assertIs(m.get("experimental", False), e.get("experimental", False))
        self.assertEqual([d["id"] for d in m.get("dependencies", [])], e["requires"])
        self.assertTrue(e["licences"])
        self.assertTrue(set(e["builds"]) <= {"USA", "EU"})
        self.assertNotIn("downloads", e)
        self.assertTrue(e["port_versions"]["minimum"])


if __name__ == "__main__":
    unittest.main()
