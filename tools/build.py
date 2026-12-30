"""Build, test, package, and export the voice-over mod.

    python tools/build.py test                 run every test (Python and host-compiled C core tests)
    python tools/build.py elf                  compile mod.elf and stage build/<id>/
    python tools/build.py release              stage build/<id>/ and write build/<id>-v<version>-recomp.zip
    python tools/build.py cemu                 build Cemu graphic pack in build/cemu/WindWakerHD_VoiceOver/
    python tools/build.py cemu-release         build Cemu graphic pack and write build/<id>-v<version>-cemu.zip
    python tools/build.py pr [--out DIR]       export a clean ZeldaWWHDMods PR folder (<out>/<id>/)

Configuration (flags override environment variables):
  --port / WWHD_PORT          ZeldaWWHDRecomp release folder (used to locate sdk/guest/include)
  --sdk                       guest SDK include folder (overrides --port)
  WWHD_TOOLCHAIN              directory containing PowerPC-capable clang and ld.lld
  --clang / CLANG             clang executable (overrides WWHD_TOOLCHAIN and PATH)
  --lld / LLD                 ld.lld executable (overrides WWHD_TOOLCHAIN and PATH)
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path

MOD = Path(__file__).resolve().parents[1]
SRC = MOD / "src"
CEMU_SRC = MOD / "cemu"
BUILD = MOD / "build"
CEMU_PACK_NAME = "WindWakerHD_VoiceOver"
MANIFEST_PATH = MOD / "manifest.json"
CATALOGUE_ENTRY_PATH = MOD / "catalogue-entry.json"


def load_manifest() -> dict:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


MANIFEST = load_manifest()
MOD_ID = MANIFEST["id"]
MOD_VERSION = MANIFEST["version"]

GUEST_CFLAGS = [
    "--target=powerpc-unknown-eabi", "-mcpu=750", "-O2", "-ffreestanding", "-fno-builtin",
    "-nostdlib", "-fno-jump-tables", "-ffunction-sections", "-fdata-sections",
    "-std=c99", "-Wall", "-Wextra", "-Werror",
]
ROOT_FILES = ["manifest.json", "README.md", "LICENSE"]
REPRODUCIBLE_ZIP_TIME = (2026, 1, 1, 0, 0, 0)


def port_dir(override: Path | None = None) -> Path:
    if override:
        return override
    env = os.environ.get("WWHD_PORT")
    if env:
        return Path(env)
    sys.exit("Port folder not set: pass --port DIR, --sdk DIR, or set WWHD_PORT")


def find_tool(name: str, override: str | None = None, env_var: str | None = None) -> str:
    if override:
        return override
    if env_var and os.environ.get(env_var):
        return os.environ[env_var]
    tc = os.environ.get("WWHD_TOOLCHAIN")
    if tc:
        tc_path = Path(tc)
        for candidate in (tc_path / name, tc_path / f"{name}.exe"):
            if candidate.exists():
                return str(candidate)
    found = shutil.which(name)
    if found:
        return found
    flag = "--clang" if name == "clang" else "--lld"
    sys.exit(f"{name} not found on PATH; pass {flag} or set WWHD_TOOLCHAIN")


def check_ppc_target(clang: str) -> None:
    result = subprocess.run([clang, "--print-targets"], capture_output=True, text=True)
    if result.returncode != 0:
        sys.exit(f"failed to run {clang} --print-targets: {result.stderr.strip()}")
    if "ppc32" not in result.stdout:
        sys.exit(f"{clang} lacks the ppc32 target; pass --clang or set WWHD_TOOLCHAIN to a clang with PowerPC support")


def run(command: list[str]) -> None:
    print(" ".join(command))
    subprocess.run(command, check=True)


def validate_catalogue_entry() -> dict:
    manifest = load_manifest()
    entry = json.loads(CATALOGUE_ENTRY_PATH.read_text(encoding="utf-8"))
    for key in ("id", "name", "description", "version", "kind", "setup"):
        if manifest.get(key) != entry.get(key):
            sys.exit(f"manifest.json / catalogue-entry.json mismatch on {key!r}")
    if [manifest["author"]] != entry["authors"]:
        sys.exit("manifest.json author does not match catalogue-entry.json authors")
    if manifest.get("experimental", False) is not entry.get("experimental", False):
        sys.exit("manifest.json / catalogue-entry.json mismatch on 'experimental'")
    if [dep["id"] for dep in manifest.get("dependencies", [])] != entry["requires"]:
        sys.exit("manifest.json dependencies do not match catalogue-entry.json requires")
    return entry


def copy_sources(dest: Path) -> None:
    src_dest = dest / "src"
    src_dest.mkdir(parents=True, exist_ok=True)
    for name in ROOT_FILES:
        shutil.copy2(MOD / name, dest / name)
    for source in sorted(SRC.iterdir()):
        if source.is_file() and source.suffix in {".c", ".h"}:
            shutil.copy2(source, src_dest / source.name)


def build_elf(sdk: Path, clang: str, lld: str) -> Path:
    if not (sdk / "wwhd_guest.h").exists():
        sys.exit(f"SDK headers not found in {sdk} (set WWHD_PORT or pass --port / --sdk)")
    check_ppc_target(clang)
    stage = BUILD / MOD_ID
    if stage.exists():
        shutil.rmtree(stage)
    (stage / "src").mkdir(parents=True)
    obj = BUILD / "mod.o"
    run([clang, *GUEST_CFLAGS, f"-I{sdk}", f"-I{SRC}", "-c", str(SRC / "mod.c"), "-o", str(obj)])
    run([lld, "-m", "elf32ppc", "-r", str(obj), "-o", str(stage / "mod.elf")])
    copy_sources(stage)
    print(f"staged {stage}")
    return stage


def build_release(stage: Path) -> Path:
    """Create a flat-root ZIP matching ZeldaWWHDMods and the port's ZIP installer."""
    zip_path = BUILD / f"{MOD_ID}-v{MOD_VERSION}-recomp.zip"
    files = sorted(p for p in stage.rglob("*") if p.is_file())
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            arcname = path.relative_to(stage).as_posix()
            info = zipfile.ZipInfo(arcname, date_time=REPRODUCIBLE_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            zf.writestr(info, path.read_bytes())
    raw = zip_path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    print(f"release {zip_path}")
    print(f"size    {len(raw)}")
    print(f"sha256  {digest}")
    return zip_path


def export_pr(out: Path) -> Path:
    """Export a source-only <out>/<id>/ directory ready to submit to ZeldaWWHDMods."""
    validate_catalogue_entry()
    target = out / MOD_ID
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    copy_sources(target)
    print(f"exported PR folder {target}")
    print(f"merge {CATALOGUE_ENTRY_PATH.name} into ZeldaWWHDMods/catalogue.json")
    return target


def build_cemu(clang: str, lld: str) -> Path:
    import cemu_patch  # noqa: PLC0415

    check_ppc_target(clang)
    stage = BUILD / "cemu" / CEMU_PACK_NAME
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    cemu_patch.compile_and_generate(stage / "patch_voiceover.asm", clang, lld)
    shutil.copy2(CEMU_SRC / "rules.txt", stage / "rules.txt")
    shutil.copy2(CEMU_SRC / "README.md", stage / "README.md")
    shutil.copy2(MOD / "LICENSE", stage / "LICENSE")
    print(f"staged Cemu graphic pack {stage}")
    return stage


def build_cemu_release(stage: Path) -> Path:
    """Create a reproducible ZIP with WindWakerHD_VoiceOver/ as top-level directory for Cemu graphicPacks/."""
    zip_path = BUILD / f"{MOD_ID}-v{MOD_VERSION}-cemu.zip"
    files = sorted(p for p in stage.rglob("*") if p.is_file())
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            arcname = f"{CEMU_PACK_NAME}/{path.relative_to(stage).as_posix()}"
            info = zipfile.ZipInfo(arcname, date_time=REPRODUCIBLE_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            zf.writestr(info, path.read_bytes())
    raw = zip_path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    print(f"cemu release {zip_path}")
    print(f"size         {len(raw)}")
    print(f"sha256       {digest}")
    return zip_path


def run_tests() -> int:
    suite = unittest.defaultTestLoader.discover(str(MOD / "tests"), pattern="test_*.py", top_level_dir=str(MOD / "tests"))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    return 0 if result.wasSuccessful() else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["elf", "release", "cemu", "cemu-release", "pr", "test"])
    parser.add_argument("--port", type=Path, help="ZeldaWWHDRecomp release folder; default: WWHD_PORT")
    parser.add_argument("--sdk", type=Path, help="guest SDK include folder")
    parser.add_argument("--clang", help="clang with the PowerPC backend")
    parser.add_argument("--lld", help="ld.lld")
    parser.add_argument("--out", type=Path, default=BUILD / "pr", help="output directory for 'pr' export")
    args = parser.parse_args()
    if args.command == "test":
        return run_tests()
    if args.command == "pr":
        export_pr(args.out)
        return 0
    clang = find_tool("clang", args.clang, "CLANG")
    lld = find_tool("ld.lld", args.lld, "LLD")
    if args.command in {"cemu", "cemu-release"}:
        stage = build_cemu(clang, lld)
        if args.command == "cemu-release":
            build_cemu_release(stage)
        return 0
    sdk = args.sdk or port_dir(args.port) / "sdk" / "guest" / "include"
    stage = build_elf(sdk, clang, lld)
    if args.command == "release":
        build_release(stage)
    return 0


if __name__ == "__main__":
    sys.exit(main())
