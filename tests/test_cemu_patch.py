"""Validate Cemu graphic pack metadata, generated patch_voiceover.asm, and --cemu-pack output."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import build  # noqa: E402
import cemu_patch  # noqa: E402
import voicepack  # noqa: E402
import wwv  # noqa: E402

LABEL_DEF_RE = re.compile(r"(?:^|\s)([A-Za-z_][A-Za-z0-9_]*):")
LABEL_REF_RE = re.compile(r"\b(?:b|bl)\s+([A-Za-z_][A-Za-z0-9_.]*)|\b([A-Za-z_][A-Za-z0-9_]*)@(?:ha|l)\b|\.ptr\s+([A-Za-z_][A-Za-z0-9_]*)")
ALLOWED_IMPORT_RE = re.compile(r"^import\.(coreinit|snd_core)\.[A-Za-z0-9_]+$")


def _find_ppc_tools() -> tuple[str, str] | None:
    candidates = [
        (shutil.which("clang"), shutil.which("ld.lld")),
        (r"C:\msys64\ucrt64\bin\clang.exe", r"C:\msys64\ucrt64\bin\ld.lld.exe"),
        (r"C:\msys64\clang64\bin\clang.exe", r"C:\msys64\clang64\bin\ld.lld.exe"),
    ]
    for clang, lld in candidates:
        if not clang or not lld or not Path(clang).exists() or not Path(lld).exists():
            continue
        try:
            res = subprocess.run([clang, "--print-targets"], capture_output=True, text=True)
        except OSError:
            continue
        if res.returncode == 0 and "ppc32" in res.stdout:
            return clang, lld
    return None


class CemuPackTests(unittest.TestCase):
    def test_rules_txt_valid(self):
        rules = (build.CEMU_SRC / "rules.txt").read_text(encoding="utf-8")
        self.assertIn("titleIds = 0005000010143500,0005000010143600", rules)
        self.assertIn("version = 7", rules)
        for var in ("$volume", "$sync_text", "$fade_ms", "$log_pages"):
            self.assertIn(f"{var} =", rules)

    def test_region_addresses_match_eu_map(self):
        eu_map_path = build.MOD.parent / "ext" / "recomp" / "tools" / "recomp" / "builds" / "eu.json"
        if not eu_map_path.is_file():
            self.skipTest("ext/recomp EU build map not present")
        data = json.loads(eu_map_path.read_text(encoding="utf-8"))

        def shift(steps, addr):
            delta = 0
            for start_hex, d in steps:
                if int(start_hex, 16) <= addr:
                    delta = d
                else:
                    break
            return (addr + delta) & 0xFFFFFFFF

        usa, eu = cemu_patch.REGIONS["USA"], cemu_patch.REGIONS["EU"]
        for key in ("advance_typing", "advance_typing_cont", "msg_only_open", "msg_only_open_cont",
                    "pic_set_number_call", "set_number", "mesg_update", "mesg_update_cont", "message_status"):
            self.assertEqual(eu[key], shift(data["code_steps"], usa[key]), f"code mismatch for {key}")
        for key in ("message_core", "only_fast_factor", "sys_setting"):
            self.assertEqual(eu[key], shift(data["data_steps"], usa[key]), f"data mismatch for {key}")

    def test_generated_patch_asm(self):
        tools = _find_ppc_tools()
        if tools is None:
            self.skipTest("PowerPC clang / ld.lld not available")
        clang, lld = tools
        with tempfile.TemporaryDirectory(prefix="wwhd_cemu_test_") as tmp:
            tmp_path = Path(tmp)
            out_asm = tmp_path / "patch_voiceover.asm"
            cemu_patch.compile_and_generate(out_asm, clang, lld, work_dir=tmp_path / "work")
            text = out_asm.read_text(encoding="utf-8")

        self.assertIn("[VoiceOverShared]\nmoduleMatches = 0x475BD29F, 0xB7E748DE", text)
        self.assertIn("[VoiceOverUSA]\nmoduleMatches = 0x475BD29F", text)
        self.assertIn("[VoiceOverEU]\nmoduleMatches = 0xB7E748DE", text)

        defined: set[str] = set()
        for line in text.splitlines():
            code = line.split(";", 1)[0].strip()
            if not code:
                continue
            for m in LABEL_DEF_RE.finditer(code):
                defined.add(m.group(1))

        imports: set[str] = set()
        for line in text.splitlines():
            code = line.split(";", 1)[0].strip()
            if not code or code.startswith("["):
                continue
            for m in LABEL_REF_RE.finditer(code):
                ref = m.group(1) or m.group(2) or m.group(3)
                if ref.startswith("import."):
                    self.assertRegex(ref, ALLOWED_IMPORT_RE, f"unexpected import {ref}")
                    imports.add(ref)
                else:
                    self.assertIn(ref, defined, f"undefined label {ref!r} in line: {code}")

        self.assertIn("import.coreinit.FSOpenFile", imports)
        self.assertIn("import.coreinit.MEMGetBaseHeapHandle", imports)
        self.assertIn("import.snd_core.AXAcquireVoiceEx", imports)
        self.assertIn("import.snd_core.AXSetVoiceOffsets", imports)

    def test_voicepack_cemu_pack(self):
        import numpy as np
        with tempfile.TemporaryDirectory(prefix="wwhd_cemu_vp_") as tmp:
            tmp_path = Path(tmp)
            audio = tmp_path / "audio"
            pack = tmp_path / "WindWakerHD_VoiceOver_Test"
            audio.mkdir()
            pcm = (np.zeros(4800, dtype=np.int16))
            import wave
            with wave.open(str(audio / "01404_01.wav"), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(wwv.SAMPLE_RATE)
                wf.writeframes(pcm.tobytes())
            rc = voicepack.main(["--audio", str(audio), "--cemu-pack", str(pack), "--cemu-name", "Test", "--jobs", "1"])
            self.assertEqual(rc, 0)
            rules = (pack / "rules.txt").read_text(encoding="utf-8")
            self.assertIn("titleIds = 0005000010143500,0005000010143600", rules)
            self.assertIn("name = Voice-over (Test)", rules)
            self.assertTrue((pack / "content" / "voice-over" / "voices.idx").is_file())
            self.assertTrue((pack / "content" / "voice-over" / "01404_01.wwv").is_file())


if __name__ == "__main__":
    unittest.main()
