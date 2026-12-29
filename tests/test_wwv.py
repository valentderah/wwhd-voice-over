import struct
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import wwv  # noqa: E402


def speech_like(seconds: float, seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * wwv.SAMPLE_RATE)) / wwv.SAMPLE_RATE
    envelope = 0.5 + 0.5 * np.sin(2 * np.pi * 3 * t)
    signal = (np.sin(2 * np.pi * 180 * t) + 0.5 * np.sin(2 * np.pi * 720 * t)
              + 0.25 * np.sin(2 * np.pi * 2400 * t)) * envelope
    signal += 0.02 * rng.standard_normal(len(t))
    return (signal / np.max(np.abs(signal)) * 20000).astype(np.int16)


def snr_db(reference: np.ndarray, decoded: np.ndarray) -> float:
    ref = reference.astype(np.float64)
    noise = ref - decoded.astype(np.float64)
    return 10 * np.log10(np.sum(ref ** 2) / max(np.sum(noise ** 2), 1e-9))


class DspCodec(unittest.TestCase):
    def test_decoder_formula(self):
        coefs = [2048, 0] + [0] * 14
        nibbles = [1, 2, 3, 4, 5, 6, 7] + [0] * 7
        frame = bytes([0x00]) + bytes((nibbles[i] << 4) | nibbles[i + 1] for i in range(0, 14, 2))
        decoded = wwv.decode_dsp(coefs, frame, 14)
        self.assertEqual(decoded.tolist(), [1, 3, 6, 10, 15, 21, 28] + [28] * 7)

    def test_decoder_negative_nibble_and_clamp(self):
        coefs = [4096, 0] + [0] * 14  # doubles the previous sample every step
        frame = bytes([0x0B]) + bytes([0x70] + [0x00] * 6)  # scale 11: nibble 7 -> 7 << 11 = 14336
        decoded = wwv.decode_dsp(coefs, frame, 14)
        self.assertEqual(decoded[0], 14336)
        self.assertEqual(decoded[1], 28672)
        self.assertEqual(decoded[2], 32767)
        frame = bytes([0x00]) + bytes([0xF0] + [0x00] * 6)  # nibble 0xF = -1
        self.assertEqual(wwv.decode_dsp([2048, 0] + [0] * 14, frame, 2).tolist(), [-1, -1])

    def test_roundtrip_snr(self):
        pcm = speech_like(1.0)
        coefs, data = wwv.encode_dsp(pcm)
        self.assertEqual(len(coefs), 16)
        self.assertEqual(len(data), -(-len(pcm) // 14) * 8)
        decoded = wwv.decode_dsp(coefs, data, len(pcm))
        self.assertGreaterEqual(snr_db(pcm, decoded), 25.0)

    def test_silence_stays_silent(self):
        pcm = np.zeros(1000, dtype=np.int16)
        coefs, data = wwv.encode_dsp(pcm)
        self.assertEqual(wwv.decode_dsp(coefs, data, 1000).tolist(), [0] * 1000)


class WwvFile(unittest.TestCase):
    def test_header_fields(self):
        data = wwv.write_wwv(speech_like(100 / wwv.SAMPLE_RATE))
        magic, version, codec, channels, rate, samples, nbytes = struct.unpack_from(">4sHBBIII", data, 0)
        self.assertEqual((magic, version, codec, channels, rate, samples, nbytes),
                         (b"WWV1", 1, 1, 1, 48000, 100, 64))
        self.assertEqual(struct.unpack_from(">hhII", data, 0x34), (0, 0, 0, 0))
        self.assertEqual(len(data), 64 + 64)

    def test_read_back(self):
        pcm = speech_like(0.2)
        header, decoded = wwv.read_wwv(wwv.write_wwv(pcm))
        self.assertEqual(header["samples"], len(pcm))
        self.assertGreaterEqual(snr_db(pcm, decoded), 25.0)

    def test_rejects_bad_magic(self):
        data = bytearray(wwv.write_wwv(speech_like(0.01)))
        data[0:4] = b"XXXX"
        with self.assertRaises(ValueError):
            wwv.read_wwv(bytes(data))


class VoiceIndex(unittest.TestCase):
    def test_sorted_roundtrip(self):
        entries = [(2047, 2, 4800), (1404, 1, 218453), (2047, 1, 96000)]
        language, read = wwv.read_index(wwv.write_index(entries, language=1))
        self.assertEqual(language, 1)
        self.assertEqual(read, sorted(entries))

    def test_layout(self):
        data = wwv.write_index([(60, 1, 10)], language=0xFFFFFFFF)
        self.assertEqual(data[:16], b"WWVI" + struct.pack(">HHII", 1, 1, 0xFFFFFFFF, 0))
        self.assertEqual(data[16:], struct.pack(">HBBII", 60, 1, 0, 10, 0))


if __name__ == "__main__":
    unittest.main()
