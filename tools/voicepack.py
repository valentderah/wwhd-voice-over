"""Build the voice-over mod's voice files from recordings named by <message>_<page>.

    python tools/voicepack.py --audio DIR --port PORT_DIR [--lines voice_lines.csv]
    python tools/voicepack.py --audio DIR --out DIR [--lines voice_lines.csv]
    python tools/voicepack.py --audio DIR --cemu-pack DIR [--cemu-name NAME] [--lines voice_lines.csv]

Every recording (wav, mp3, flac, ogg) is named <message>_<page>.<ext>, for example 02047_01.wav.
Each one becomes <message>_<page>.wwv (mono 48 kHz DSP-ADPCM, at most 1 MiB, about 38 s), and
voices.idx lists them. When --lines is provided, filenames are also validated against that CSV
(warning on voice=no rows). With --port, files go to the port's Data/<mod-id> folder. With
--cemu-pack, files go to <DIR>/content/voice-over/ with a ready-to-enable Cemu rules.txt.
Unchanged recordings are not encoded again; stale .wwv files without a matching recording are removed.
"""
import argparse
import csv
import hashlib
import json
import math
import multiprocessing
import os
import re
import sys
from pathlib import Path

from build import MOD_ID
import wwv

AUDIO_EXTENSIONS = {".wav", ".mp3", ".flac", ".ogg"}
STEM_RE = re.compile(r"^(\d{1,5})_(\d{1,2})$")
CACHE_NAME = ".cache.json"
INDEX_NAME = "voices.idx"
MOD_DATA = Path("data") / "user" / "ModManager" / "Data" / MOD_ID


def read_lines(path: Path) -> dict[str, tuple[int, int, str]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return {row["line_id"]: (int(row["label"].split("-")[0]), int(row["page"]), row["voice"])
                for row in csv.DictReader(f)}


def parse_stem(stem: str) -> tuple[int, int] | None:
    match = STEM_RE.match(stem)
    if not match:
        return None
    message, page = int(match.group(1)), int(match.group(2))
    if not (0 <= message <= 0xFFFF and 1 <= page <= 0xFF):
        return None
    return message, page


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def encoded_size(samples: int) -> int:
    return wwv.WWV_HEADER.size + math.ceil(samples / wwv.FRAME_SAMPLES) * wwv.FRAME_BYTES


def encode_one(job: tuple[str, str, str]) -> tuple[str, int, str]:
    """(line_id, source, target) -> (line_id, samples, error)"""
    line_id, source, target = job
    try:
        pcm = wwv.load_audio(source)
    except Exception as e:  # miniaudio raises its own DecodeError subclasses
        return line_id, 0, f"{line_id}: cannot read {source}: {e}"
    if encoded_size(len(pcm)) > wwv.MAX_FILE_BYTES:
        return line_id, 0, f"{line_id}: {len(pcm) / wwv.SAMPLE_RATE:.1f} s is too long (the limit is 1 MiB, about 38 s)"
    Path(target).write_bytes(wwv.write_wwv(pcm))
    return line_id, len(pcm), ""


def build(audio: Path, lines_csv: Path | None, out: Path, language: int, jobs: int) -> int:
    lines = read_lines(lines_csv) if lines_csv else None
    errors, warnings, sources, keys = [], [], {}, {}
    for path in sorted(audio.iterdir()):
        if path.suffix.lower() not in AUDIO_EXTENSIONS:
            continue
        line_id = path.stem
        if line_id in sources:
            errors.append(f"{line_id}: two recordings ({sources[line_id].name}, {path.name})")
            continue
        if lines is not None:
            if line_id not in lines:
                errors.append(f"{line_id}: no such line in {lines_csv.name} ({path.name})")
                continue
            keys[line_id] = (lines[line_id][0], lines[line_id][1])
            if lines[line_id][2] == "no":
                warnings.append(f"{line_id}: the script marks this page as not voiced")
        else:
            parsed = parse_stem(line_id)
            if parsed is None:
                errors.append(f"{line_id}: expected <message>_<page> filename (0..65535 and 1..255), got {path.name}")
                continue
            keys[line_id] = parsed
        sources[line_id] = path
    out.mkdir(parents=True, exist_ok=True)
    cache_path = out / CACHE_NAME
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    samples, todo, digests = {}, [], {}
    for line_id, path in sources.items():
        digests[line_id] = sha256(path)
        cached = cache.get(line_id)
        if cached and cached["sha256"] == digests[line_id] and (out / f"{line_id}.wwv").exists():
            samples[line_id] = cached["samples"]
        else:
            todo.append((line_id, str(path), str(out / f"{line_id}.wwv")))
    if errors:
        for line in errors + warnings:
            print(line, file=sys.stderr)
        return 1
    if jobs > 1 and len(todo) > 1:
        with multiprocessing.Pool(jobs) as pool:
            results = pool.map(encode_one, todo)
    else:
        results = [encode_one(job) for job in todo]
    errors = [error for _, _, error in results if error]
    samples.update({line_id: n for line_id, n, error in results if not error})
    for line in errors + warnings:
        print(line, file=sys.stderr)
    if errors:
        return 1
    for stale in out.glob("*.wwv"):
        if stale.stem not in sources:
            stale.unlink()
    entries = [(keys[line_id][0], keys[line_id][1], n) for line_id, n in samples.items()]
    (out / INDEX_NAME).write_bytes(wwv.write_index(entries, language))
    cache_path.write_text(json.dumps({line_id: {"sha256": digests[line_id], "samples": n}
                                      for line_id, n in samples.items()}, indent=1))
    total = sum(samples.values()) / wwv.SAMPLE_RATE
    print(f"{len(samples)} voice files ({len(todo)} encoded), {total / 60:.1f} min, in {out}")
    return 0


def write_cemu_rules(pack_dir: Path, name: str) -> None:
    rules = (
        "[Definition]\n"
        "titleIds = 0005000010143500,0005000010143600\n"
        f"name = Voice-over ({name})\n"
        f'path = "The Legend of Zelda: The Wind Waker HD/Mods/Voice-over ({name})"\n'
        f'description = "{name} voice pack for Voice-over (enable together with Mods/Voice-over)."\n'
        "version = 7\n"
    )
    pack_dir.mkdir(parents=True, exist_ok=True)
    (pack_dir / "rules.txt").write_text(rules, encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--audio", type=Path, required=True, help="folder of <message>_<page>.<ext> recordings")
    parser.add_argument("--lines", type=Path, default=None, help="optional voice_lines.csv for validation")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--port", type=Path, help=f"port release folder: writes to its Data/{MOD_ID}")
    target.add_argument("--out", type=Path, help="any output folder")
    target.add_argument("--cemu-pack", type=Path, help="Cemu graphic pack folder: writes content/voice-over/ and rules.txt")
    parser.add_argument("--cemu-name", default="Custom", help="display name for Cemu voice pack (default: Custom)")
    parser.add_argument("--language", type=lambda v: int(v, 0), default=wwv.LANGUAGE_ANY,
                        help="game language code the text belongs to (default: any)")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    args = parser.parse_args(argv)
    if args.cemu_pack is not None:
        out = args.cemu_pack / "content" / MOD_ID
        rc = build(args.audio, args.lines, out, args.language, args.jobs)
        if rc == 0:
            write_cemu_rules(args.cemu_pack, args.cemu_name)
        return rc
    out = args.out or args.port / MOD_DATA
    return build(args.audio, args.lines, out, args.language, args.jobs)


if __name__ == "__main__":
    sys.exit(main())
