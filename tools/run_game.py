"""Run the port headless with scripted input and keep its log.

    python tools/run_game.py NAME --seconds 120 [--press SPEC] [--setup] [--env KEY=VALUE ...]

The run gets a fresh folder build/runs/NAME with a copy of the port's saves (or --save DIR),
hidden windows, no host input and no audio device. --option sets a mod option (log_pages=true). --press is WWHD_PRESS (TV frames:
"150-158:8000,300-308:8000"); --spam-a FROM:TO:EVERY presses A periodically. --setup installs the
staged package build/voice-over through the Mods tab (as Choose folder does) and drives its setup.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from build import BUILD, MOD_ID, port_dir

BUTTON_A = 0x8000


def spam(spec: str) -> str:
    start, end, every = (int(x) for x in spec.split(":"))
    return ",".join(f"{f}-{f + 6}:{BUTTON_A:x}" for f in range(start, end, every))


def set_options(manager: Path, options: dict[str, str]) -> None:
    path = manager / "profiles.json"
    database = json.loads(path.read_text())
    config = database["profiles"][database["active"]].setdefault("config", {}).setdefault(MOD_ID, {})
    config.update({key: json.loads(value) for key, value in options.items()})
    path.write_text(json.dumps(database))


def launch(command: list[str], cwd: Path, env: dict[str, str], seconds: float, log_path: Path,
           until: str | None = None) -> int | None:
    """Runs the game until `seconds` pass (or `until` appears in its log) and stops it."""
    with log_path.open("w", encoding="utf-8", errors="replace") as log:
        process = subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + seconds
        while process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.5)
            if until and until in log_path.read_text(encoding="utf-8", errors="replace"):
                break
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
    return process.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("name")
    parser.add_argument("--seconds", type=float, default=120)
    parser.add_argument("--press", default="")
    parser.add_argument("--spam-a", help="FROM:TO:EVERY in TV frames")
    parser.add_argument("--save", type=Path)
    parser.add_argument("--setup", action="store_true")
    parser.add_argument("--env", action="append", default=[])
    parser.add_argument("--port", type=Path, default=None, help="ZeldaWWHDRecomp release folder; default: WWHD_PORT")
    parser.add_argument("--option", action="append", default=[], help="mod option ID=JSON value, kept in the port's profile")
    args = parser.parse_args()

    port = port_dir(args.port)
    data = port / "data"
    active = json.loads((data / "code-mods-active.json").read_text())
    exe = Path(active["exe"])
    manager = data / "user" / "ModManager"
    game = json.loads((data / "install.json").read_text()).get("game_dir")
    run_dir = BUILD / "runs" / args.name
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    shutil.copytree(args.save or data / "save", run_dir / "save")

    if args.option:
        set_options(manager, dict(item.split("=", 1) for item in args.option))

    presses = [p for p in [args.press, spam(args.spam_a) if args.spam_a else ""] if p]
    env = {k: v for k, v in os.environ.items() if not k.startswith("WWHD_")}
    env.update(WWHD_CODE_MODS="1", WWHD_NO_AUDIO="1", WWHD_NO_HOST_INPUT="1", WWHD_HIDDEN_WINDOWS="1",
               WWHD_MOD_MANAGER_DIR=str(manager), WWHD_STATE_DIR=str(run_dir / "states"),
               WWHD_GUEST_BUILD_CONFIG=str(data / "guest-sdk.json"), WWHD_TEST_TRUST_NATIVE_MODS=MOD_ID)
    if presses:
        env["WWHD_PRESS"] = ",".join(presses)
    if args.setup:
        env.update(WWHD_TEST_MOD_SETUP=MOD_ID, WWHD_TEST_OVERLAY="open:mods@700",
                   WWHD_TEST_MOD_INSTALL=str(BUILD / MOD_ID))
    for item in args.env:
        key, _, value = item.partition("=")
        env[key] = value

    command = [str(exe), "--save", str(run_dir / "save")]
    if game:
        command[1:1] = ["--game", game]
    if args.setup and (manager / "Mods" / MOD_ID).exists():
        # an installed package is switched off (and unloaded by the restart) before it can be updated
        off = {k: v for k, v in env.items() if k not in ("WWHD_TEST_MOD_SETUP", "WWHD_TEST_MOD_INSTALL")}
        off["WWHD_TEST_MOD_DISABLE"] = MOD_ID
        launch(command, run_dir, off, 45, run_dir / "disable.log")
    log_path = run_dir / "runtime.log"
    code = launch(command, run_dir, env, args.seconds, log_path, until="[setup test] ready " + MOD_ID if args.setup else None)
    print(f"log: {log_path} (exit {code})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
