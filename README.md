English | [Русский](README.ru.md)

## Wind Waker HD Voice-over

<p>
  <a href="https://github.com/valentderah/wwhd-voice-over/releases">Releases</a> ·
  <a href="#installation">Installation</a> ·
  <a href="#voice-packs">Voice Packs</a> ·
  <a href="https://www.donationalerts.com/r/valentderah">Support Project</a>
</p>

Language-agnostic voice-over mod for *The Legend of Zelda: The Wind Waker HD* (`ZeldaWWHDRecomp` PC port and **Cemu** Wii U emulator, USA & EU).<br>
Plays recorded dialogue audio per page from `voice-over/` without modifying game files. Optionally paces typed text to match the audio.

## Options

All options update live while playing.

| Option | Default | Description |
|---|---:|---|
| `volume` | `100` | Voice volume (`0–200%`, updates mid-sentence) |
| `sync_text` | `false` | Type dialogue text at the pace of the voice |
| `fade_ms` | `150` | Fade-out when skipping ahead (`0–1000 ms`) |
| `log_pages` | `false` | Log every displayed dialogue page (`page ... voice yes/no`) |

## Installation

### Option 1: Release archive

1. Download `voice-over-vX.Y.Z-recomp.zip` from [releases](https://github.com/valentderah/wwhd-voice-over/releases).
2. In the game, open **Settings → Mods → More → Install from a file or folder** and select `voice-over-vX.Y.Z-recomp.zip`.
3. Enable **Use code mods**, restart the game, run setup for **Voice-over**, and enable it.

### Option 2: Cemu (Wii U emulator, USA & EU)

1. Download `voice-over-vX.Y.Z-cemu.zip` from [releases](https://github.com/valentderah/wwhd-voice-over/releases) and extract `WindWakerHD_VoiceOver/` into your Cemu `graphicPacks/` folder.
2. Install a voice pack using either method:
   - Extract a companion voice pack graphic pack (e.g. `WindWakerHD_VoiceOver_Russian/`) into `graphicPacks/` and enable both packs in Cemu.
   - Or place `voices.idx` and `*.wwv` flat into `WindWakerHD_VoiceOver/content/voice-over/`.
3. Enable **The Legend of Zelda: The Wind Waker HD → Mods → Voice-over** in Cemu's Graphic Packs window and select your presets (`Voice Volume`, `Sync Text Speed to Voice`, `Fade-out on Skip`, `Log Dialogue Pages`).

### Option 3: Build from source

<details>
<summary>More details</summary>

Requirements:
- Python 3.10+ and `pip install -r requirements.txt` (`numpy`, `miniaudio`)
- `clang` on `PATH` for host C tests (or `CLANG` / `WWHD_TOOLCHAIN`)
- PowerPC-capable `clang` (`ppc32` target) + `ld.lld` (`WWHD_TOOLCHAIN`, `--clang`, `--lld`) and a `ZeldaWWHDRecomp` release folder (`WWHD_PORT`, `--port`, or `--sdk` — only required for `elf`/`release`)

```powershell
# Run Python, manifest, Cemu patch, and host-compiled C core tests
python tools/build.py test

# Compile mod.elf and stage build/voice-over/
python tools/build.py elf --port "<PORT_DIR>"

# Build flat-root release archive build/voice-over-v<version>-recomp.zip (prints size and SHA-256)
python tools/build.py release --port "<PORT_DIR>"

# Build Cemu graphic pack and archive build/voice-over-v<version>-cemu.zip (no port SDK needed)
python tools/build.py cemu-release --clang "<PPC_CLANG>" --lld "<LLD>"

# Export a source-only folder for a ZeldaWWHDMods PR (build/pr/voice-over/)
python tools/build.py pr
```

Technical details (binary formats, DSP-ADPCM formula, hooks, limits): [docs/format.md](docs/format.md).

</details>

## Voice Packs

Voice packs are distributed separately from the mod. Extract `.wwv` files and `voices.idx` **flat** into a single folder (no subfolders):

```text
# ZeldaWWHDRecomp
<PORT_DIR>\data\user\ModManager\Data\voice-over\
  voices.idx
  01404_01.wwv
  03033_01.wwv
  ...

# Cemu (companion voice pack)
<CEMU_DIR>\graphicPacks\WindWakerHD_VoiceOver_<Name>\
  rules.txt
  content\voice-over\
    voices.idx
    01404_01.wwv
    03033_01.wwv
    ...
```

Updating a voice pack replaces only the files in that folder; the mod does not need to be reinstalled.

<details>
<summary>Create your own voice pack</summary>

1. **Find page IDs (`<message>_<page>`):**
   - Extract the dialogue script from your own game dump (no game text is stored in this repo):
     ```powershell
     python tools/extract.py --game "<GAME_DIR>" --pack UsEnglish --lang en
     ```
     Supports USA/EU/JP packs (`UsEnglish`, `EuEnglish`, `EuGerman`, `EuFrench`, `EuItalian`, `EuSpanish`, `JpJapanese`). Writes `dialogue/<lang>/voice_lines.csv`, `by_speaker/*.csv`, and `needs_review.csv`.
   - Or enable `log_pages` in the mod's in-game options to log every displayed page (`page w 03033_01 chars 0-130 voice no`).

2. **Name recordings & pack:**

   Place `.wav`, `.mp3`, `.flac`, or `.ogg` recordings named `<message>_<page>.<ext>` (for example `01404_01.wav`, `03033_01.mp3`) in a folder and run:

   ```powershell
   # Pack directly into your local port
   python tools/voicepack.py --audio "<AUDIO_DIR>" --port "<PORT_DIR>"

   # Pack as a Cemu graphic pack (writes rules.txt and content/voice-over/)
   python tools/voicepack.py --audio "<AUDIO_DIR>" --cemu-pack "<OUT_DIR>\WindWakerHD_VoiceOver_English" --cemu-name "English"

   # Pack into a standalone folder (to zip and distribute)
   python tools/voicepack.py --audio "<AUDIO_DIR>" --out "<OUT_DIR>"

   # Optional: validate against voice_lines.csv and lock to a game language ID
   python tools/voicepack.py --audio "<AUDIO_DIR>" --lines "dialogue/en/voice_lines.csv" --language 0 --out "<OUT_DIR>"
   ```

   Unchanged files are cached; stale `.wwv` files without a source recording are removed. Max file size is 1 MiB (~38 s mono 48 kHz DSP-ADPCM). Binary format details: [docs/format.md](docs/format.md).

</details>
