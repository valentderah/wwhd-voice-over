import contextlib
import csv
import io
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import voicepack  # noqa: E402
import wwv  # noqa: E402


def write_wav(path: Path, seconds: float, rate: int = 48000, channels: int = 1) -> None:
    t = np.arange(int(seconds * rate)) / rate
    mono = (np.sin(2 * np.pi * 220 * t) * 12000).astype(np.int16)
    frames = np.repeat(mono[:, None], channels, 1).reshape(-1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames.astype("<i2").tobytes())


def write_lines(path: Path, rows: list[tuple[str, str]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["line_id", "label", "page", "voice"])
        for line_id, voice in rows:
            label, page = line_id.split("_")
            w.writerow([line_id, label, int(page), voice])


class VoicePack(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.audio = self.tmp / "audio"
        self.audio.mkdir()
        self.out = self.tmp / "out"
        self.lines = self.tmp / "voice_lines.csv"
        write_lines(self.lines, [("01404_01", "yes"), ("02047_02", "yes"), ("00060_01", "no")])

    def run_cli(self, *extra: str) -> tuple[int, str]:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = voicepack.main(["--audio", str(self.audio), "--lines", str(self.lines),
                                   "--out", str(self.out), "--jobs", "1", *extra])
        return code, err.getvalue()

    def test_builds_files_and_index(self):
        write_wav(self.audio / "01404_01.wav", 0.5)
        write_wav(self.audio / "02047_02.wav", 0.25)
        code, _ = self.run_cli("--language", "1")
        self.assertEqual(code, 0)
        self.assertTrue((self.out / "01404_01.wwv").exists())
        language, rows = wwv.read_index((self.out / "voices.idx").read_bytes())
        self.assertEqual(language, 1)
        self.assertEqual(rows, [(1404, 1, 24000), (2047, 2, 12000)])

    def test_unknown_line_fails(self):
        write_wav(self.audio / "99999_01.wav", 0.1)
        code, err = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("99999_01", err)

    def test_too_long_fails_naming_the_line(self):
        write_wav(self.audio / "01404_01.wav", 39.0)
        code, err = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("01404_01", err)
        self.assertFalse((self.out / "voices.idx").exists())

    def test_stereo_44k_becomes_mono_48k(self):
        write_wav(self.audio / "01404_01.wav", 1.0, rate=44100, channels=2)
        code, _ = self.run_cli()
        self.assertEqual(code, 0)
        header, _ = wwv.read_wwv((self.out / "01404_01.wwv").read_bytes())
        self.assertLessEqual(abs(header["samples"] - 48000), 2)

    def test_unvoiced_line_warns_and_is_kept(self):
        write_wav(self.audio / "00060_01.wav", 0.1)
        code, err = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("00060_01", err)
        self.assertTrue((self.out / "00060_01.wwv").exists())

    def test_unchanged_source_is_not_reencoded(self):
        write_wav(self.audio / "01404_01.wav", 0.2)
        self.assertEqual(self.run_cli()[0], 0)
        stamp = (self.out / "01404_01.wwv").stat().st_mtime_ns
        self.assertEqual(self.run_cli()[0], 0)
        self.assertEqual((self.out / "01404_01.wwv").stat().st_mtime_ns, stamp)

    def test_removed_source_drops_its_file(self):
        write_wav(self.audio / "01404_01.wav", 0.2)
        write_wav(self.audio / "02047_02.wav", 0.2)
        self.assertEqual(self.run_cli()[0], 0)
        (self.audio / "02047_02.wav").unlink()
        self.assertEqual(self.run_cli()[0], 0)
        self.assertFalse((self.out / "02047_02.wwv").exists())
        _, rows = wwv.read_index((self.out / "voices.idx").read_bytes())
        self.assertEqual([r[:2] for r in rows], [(1404, 1)])

    def test_builds_without_lines_csv(self):
        write_wav(self.audio / "01404_01.wav", 0.2)
        write_wav(self.audio / "02047_02.wav", 0.1)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = voicepack.main(["--audio", str(self.audio), "--out", str(self.out), "--jobs", "1"])
        self.assertEqual(code, 0, err.getvalue())
        _, rows = wwv.read_index((self.out / "voices.idx").read_bytes())
        self.assertEqual([(m, p) for m, p, _ in rows], [(1404, 1), (2047, 2)])

    def test_invalid_stem_without_lines_csv_fails(self):
        write_wav(self.audio / "intro.wav", 0.1)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = voicepack.main(["--audio", str(self.audio), "--out", str(self.out), "--jobs", "1"])
        self.assertEqual(code, 1)
        self.assertIn("intro", err.getvalue())


if __name__ == "__main__":
    unittest.main()
