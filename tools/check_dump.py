"""Find a recording inside an audio dump of the game (WWHD_AUDIO_DUMP) by cross-correlation.

    python tools/check_dump.py DUMP.wav RECORDING [RECORDING ...]

Prints, per recording, where it starts in the dump (seconds) and how clearly it stands out
(peak / median of the correlation; a recording that is there scores in the hundreds, noise stays under ~15). The dump's WAV header is
written only at exit; a dump of a stopped game is read from its data after the header.
"""
import argparse
import struct
import sys
from pathlib import Path

import numpy as np

import wwv

RATE = 8000  # correlation rate


def read_dump(path: Path) -> tuple[np.ndarray, int]:
    data = path.read_bytes()
    channels, rate = struct.unpack_from("<HI", data, 22)
    start = data.find(b"data") + 8
    body = data[start:]
    body = body[:len(body) - len(body) % (2 * channels)]
    pcm = np.frombuffer(body, dtype="<i2").reshape(-1, channels).astype(np.float64).mean(1)
    return pcm, rate


def resample(x: np.ndarray, rate: int) -> np.ndarray:
    n = int(len(x) * RATE / rate)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)


def locate(dump: np.ndarray, voice: np.ndarray) -> tuple[float, float]:
    size = 1 << int(np.ceil(np.log2(len(dump) + len(voice))))
    corr = np.fft.irfft(np.fft.rfft(dump, size) * np.conj(np.fft.rfft(voice, size)), size)[:len(dump)]
    sums = np.concatenate([[0.0], np.cumsum(dump ** 2)])
    ends = np.minimum(np.arange(len(dump)) + len(voice), len(dump))
    energy = np.sqrt(sums[ends] - sums[:len(dump)] + 1e-9)  # the dump's energy under the recording at each lag
    score = np.abs(corr) / energy
    peak = int(np.argmax(score))
    return peak / RATE, float(score[peak] / (np.median(score) + 1e-12))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("dump", type=Path)
    parser.add_argument("recordings", type=Path, nargs="+")
    args = parser.parse_args()
    raw, rate = read_dump(args.dump)
    dump = resample(raw, rate)
    print(f"dump: {len(raw) / rate:.1f} s at {rate} Hz")
    for recording in args.recordings:
        voice = resample(wwv.load_audio(recording).astype(np.float64), wwv.SAMPLE_RATE)
        at, clarity = locate(dump, voice)
        print(f"{recording.name}: at {at:.2f} s, clarity {clarity:.1f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
