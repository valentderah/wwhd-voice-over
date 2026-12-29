import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import check_dump  # noqa: E402
from test_wwv import speech_like  # noqa: E402


class Locate(unittest.TestCase):
    def test_finds_a_voice_under_noise(self):
        rng = np.random.default_rng(3)
        voice = check_dump.resample(speech_like(1.0, seed=5).astype(np.float64), 48000)
        dump = rng.standard_normal(check_dump.RATE * 10) * 3000
        dump[3 * check_dump.RATE:3 * check_dump.RATE + len(voice)] += voice * 0.5
        at, clarity = check_dump.locate(dump, voice)
        self.assertAlmostEqual(at, 3.0, places=2)
        self.assertGreater(clarity, 8)

    def test_absent_voice_is_not_clear(self):
        rng = np.random.default_rng(4)
        voice = check_dump.resample(speech_like(1.0, seed=5).astype(np.float64), 48000)
        _, clarity = check_dump.locate(rng.standard_normal(check_dump.RATE * 10) * 3000, voice)
        self.assertLess(clarity, 8)


if __name__ == "__main__":
    unittest.main()
