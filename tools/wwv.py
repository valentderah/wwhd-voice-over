"""Voice files of the voice-over mod: DSP-ADPCM codec, .wwv files and the voices.idx index.

Formats (big-endian) are specified in docs/format.md. The decoder here is the
reference: src/voice_core.h must produce exactly the same samples.
"""
import struct

import miniaudio
import numpy as np

SAMPLE_RATE = 48000
FRAME_SAMPLES = 14
FRAME_BYTES = 8
CODEC_DSP_ADPCM = 1
WWV_MAGIC = b"WWV1"
WWV_HEADER = struct.Struct(">4sHBBIII16hhhII")
INDEX_MAGIC = b"WWVI"
INDEX_HEADER = struct.Struct(">4sHHII")
INDEX_ENTRY = struct.Struct(">HBBII")
LANGUAGE_ANY = 0xFFFFFFFF
MAX_FILE_BYTES = 1024 * 1024
PREDICTORS = 8
SCALES = 13
KMEANS_ITERATIONS = 10


def clamp16(value):
    return np.clip(value, -32768, 32767)


def _sign4(nibble: int) -> int:
    return nibble - 16 if nibble >= 8 else nibble


def decode_dsp(coefs: list[int], data: bytes, samples: int) -> np.ndarray:
    out = np.zeros(samples, dtype=np.int16)
    h1 = h2 = 0
    n = 0
    for frame in range(0, len(data), FRAME_BYTES):
        header = data[frame]
        c1, c2 = coefs[(header >> 4) * 2], coefs[(header >> 4) * 2 + 1]
        scale = header & 0x0F
        for i in range(FRAME_SAMPLES):
            if n >= samples:
                return out
            byte = data[frame + 1 + i // 2]
            nibble = _sign4(byte >> 4 if i % 2 == 0 else byte & 0x0F)
            value = (((nibble << scale) << 11) + 1024 + c1 * h1 + c2 * h2) >> 11
            value = max(-32768, min(32767, value))
            out[n] = value
            h2, h1 = h1, value
            n += 1
    return out


def _frame_predictors(pcm: np.ndarray) -> np.ndarray:
    """Least-squares order-2 predictor of every 14-sample frame (with its two samples of history)."""
    x = np.concatenate([np.zeros(2), pcm.astype(np.float64)])
    frames = len(pcm) // FRAME_SAMPLES
    if frames == 0:
        return np.zeros((0, 2))
    idx = np.arange(frames)[:, None] * FRAME_SAMPLES + np.arange(FRAME_SAMPLES)[None, :] + 2
    target, h1, h2 = x[idx], x[idx - 1], x[idx - 2]
    a11, a12, a22 = (h1 * h1).sum(1), (h1 * h2).sum(1), (h2 * h2).sum(1)
    b1, b2 = (h1 * target).sum(1), (h2 * target).sum(1)
    det = a11 * a22 - a12 * a12
    energy = (target * target).sum(1)
    usable = (np.abs(det) > 1e-6 * np.maximum(a11 * a22, 1.0)) & (energy > FRAME_SAMPLES * 16.0)
    c1 = np.where(usable, (b1 * a22 - b2 * a12) / np.where(usable, det, 1.0), 0.0)
    c2 = np.where(usable, (b2 * a11 - b1 * a12) / np.where(usable, det, 1.0), 0.0)
    stable = (np.abs(c2) < 1.0) & (np.abs(c1) < 1.0 - c2)
    return np.stack([c1, c2], 1)[usable & stable]


def _coefficients(pcm: np.ndarray) -> list[int]:
    """Eight predictor pairs (Q11): k-means over the frames' own predictors, plus (0, 0)."""
    points = _frame_predictors(pcm)
    centers = np.zeros((PREDICTORS, 2))
    if len(points):
        order = np.argsort(points[:, 0])
        seeds = order[np.linspace(0, len(order) - 1, PREDICTORS - 1).astype(int)]
        found = points[seeds].copy()
        for _ in range(KMEANS_ITERATIONS):
            nearest = np.argmin(((points[:, None, :] - found[None, :, :]) ** 2).sum(2), 1)
            for k in range(len(found)):
                members = points[nearest == k]
                if len(members):
                    found[k] = members.mean(0)
        centers[1:] = found
    q = np.clip(np.rint(centers * 2048), -32768, 32767).astype(int)
    return [int(v) for v in q.reshape(-1)]


def encode_dsp(pcm: np.ndarray) -> tuple[list[int], bytes]:
    pcm = np.asarray(pcm, dtype=np.int16)
    coefs = _coefficients(pcm)
    c = np.array(coefs, dtype=np.int64).reshape(PREDICTORS, 2)
    cand_pred = np.repeat(np.arange(PREDICTORS), SCALES)
    cand_scale = np.tile(np.arange(SCALES), PREDICTORS)
    c1, c2 = c[cand_pred, 0], c[cand_pred, 1]
    step = (np.int64(1) << cand_scale) * 2048
    frames = -(-len(pcm) // FRAME_SAMPLES)
    padded = np.zeros(frames * FRAME_SAMPLES, dtype=np.int64)
    padded[:len(pcm)] = pcm
    out = bytearray(frames * FRAME_BYTES)
    h1 = h2 = 0
    for f in range(frames):
        x = padded[f * FRAME_SAMPLES:(f + 1) * FRAME_SAMPLES]
        ch1 = np.full(len(c1), h1, dtype=np.int64)
        ch2 = np.full(len(c1), h2, dtype=np.int64)
        error = np.zeros(len(c1), dtype=np.int64)
        nibbles = np.zeros((FRAME_SAMPLES, len(c1)), dtype=np.int64)
        for i in range(FRAME_SAMPLES):
            prediction = c1 * ch1 + c2 * ch2
            n = np.clip(np.rint((x[i] * 2048 - prediction) / step), -8, 7).astype(np.int64)
            value = clamp16((((n << cand_scale) << 11) + 1024 + prediction) >> 11)
            error += (x[i] - value) ** 2
            nibbles[i] = n
            ch2, ch1 = ch1, value
        best = int(np.argmin(error))
        h1, h2 = int(ch1[best]), int(ch2[best])
        out[f * FRAME_BYTES] = (int(cand_pred[best]) << 4) | int(cand_scale[best])
        codes = nibbles[:, best] & 0x0F
        for i in range(0, FRAME_SAMPLES, 2):
            out[f * FRAME_BYTES + 1 + i // 2] = int(codes[i] << 4 | codes[i + 1])
    return coefs, bytes(out)


def write_wwv(pcm: np.ndarray) -> bytes:
    coefs, data = encode_dsp(pcm)
    header = WWV_HEADER.pack(WWV_MAGIC, 1, CODEC_DSP_ADPCM, 1, SAMPLE_RATE, len(pcm), len(data),
                             *coefs, 0, 0, 0, 0)
    return header + data


def read_wwv(blob: bytes) -> tuple[dict, np.ndarray]:
    if len(blob) < WWV_HEADER.size:
        raise ValueError("file shorter than the .wwv header")
    fields = WWV_HEADER.unpack_from(blob, 0)
    magic, version, codec, channels, rate, samples, nbytes = fields[:7]
    coefs = list(fields[7:23])
    if magic != WWV_MAGIC or version != 1 or codec != CODEC_DSP_ADPCM or channels != 1:
        raise ValueError("not a version 1 mono DSP-ADPCM .wwv file")
    if len(blob) < WWV_HEADER.size + nbytes:
        raise ValueError("file shorter than its data")
    header = {"rate": rate, "samples": samples, "coefs": coefs}
    return header, decode_dsp(coefs, blob[WWV_HEADER.size:WWV_HEADER.size + nbytes], samples)


def write_index(entries: list[tuple[int, int, int]], language: int) -> bytes:
    rows = sorted(entries)
    out = [INDEX_HEADER.pack(INDEX_MAGIC, 1, len(rows), language, 0)]
    out += [INDEX_ENTRY.pack(message, page, 0, samples, 0) for message, page, samples in rows]
    return b"".join(out)


def read_index(blob: bytes) -> tuple[int, list[tuple[int, int, int]]]:
    magic, version, count, language, _ = INDEX_HEADER.unpack_from(blob, 0)
    if magic != INDEX_MAGIC or version != 1:
        raise ValueError("not a version 1 voices.idx")
    rows = []
    for i in range(count):
        message, page, _, samples, _ = INDEX_ENTRY.unpack_from(blob, INDEX_HEADER.size + i * INDEX_ENTRY.size)
        rows.append((message, page, samples))
    return language, rows


def load_audio(path) -> np.ndarray:
    """Any file miniaudio reads (wav, mp3, flac, ogg) as mono 16-bit 48 kHz."""
    sound = miniaudio.decode_file(str(path), output_format=miniaudio.SampleFormat.SIGNED16,
                                  nchannels=1, sample_rate=SAMPLE_RATE)
    return np.frombuffer(sound.samples, dtype=np.int16).copy()
