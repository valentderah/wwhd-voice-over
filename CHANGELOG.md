# Changelog

All notable changes to `wwhd-voice-over` are documented here.

## [v0.2.1] — 2027-01-01

### Which file to download

| Platform | Archive | Install location |
|---|---|---|
| **ZeldaWWHDRecomp** (PC port, USA & EU) | `voice-over-v0.2.1-recomp.zip` | **Settings → Mods → More → Install from a file or folder** |
| **Cemu** (Wii U emulator, USA & EU) | `voice-over-v0.2.1-cemu.zip` | Extract `WindWakerHD_VoiceOver/` into `graphicPacks/` |

> **Note:** Voice packs (`.wwv` + `voices.idx`) are distributed separately from the mod and work identically on both platforms.

### Fixed
- **ZeldaWWHDRecomp opening cutscene timing:** defer opening narration (`SOURCE_PICTURE`) until the `T_Msg_00` textbox pane hierarchy actually fades in (`alpha >= 8` and visible), preventing narration from starting before captions appear.
- **ZeldaWWHDRecomp opening cutscene skip:** fade out any active opening narration and clear pending picture-message state in `opening_destroy` (`0x026BE5B4`) when skipping or leaving the intro.

**Full Changelog:** https://github.com/valentderah/wwhd-voice-over/compare/v0.2.0...v0.2.1

## [v0.2.0] — 2026-12-30

### Which file to download

| Platform | Archive | Install location |
|---|---|---|
| **ZeldaWWHDRecomp** (PC port, USA & EU) | `voice-over-v0.2.0-recomp.zip` | **Settings → Mods → More → Install from a file or folder** |
| **Cemu** (Wii U emulator, USA & EU) | `voice-over-v0.2.0-cemu.zip` | Extract `WindWakerHD_VoiceOver/` into `graphicPacks/` |

> **Note:** Voice packs (`.wwv` + `voices.idx`) are distributed separately from the mod and work identically on both platforms.

### Added
- **Cemu (Wii U emulator) support** for **USA** (`0005000010143500`) and **EU** (`0005000010143600`) via a native `WindWakerHD_VoiceOver` graphic pack (`cemu/cemu_mod.c`, `cemu/rules.txt`, `tools/cemu_patch.py`).
  - Reads `/vol/content/voice-over/voices.idx` and `*.wwv` directly through CafeOS `coreinit` FS (64-byte aligned buffers in `MEM2`, safe error handling when files are absent).
  - Plays `.wwv` DSP-ADPCM natively through `snd_core` (`AX`) at 48 kHz → 32 kHz on both TV and GamePad/DRC, with `AXGetVoiceOffsets`-based progress tracking for optional text syncing.
- **Cemu graphic pack presets** in `rules.txt`:
  - **Voice Volume** (`0% (Muted)`–`200%`, default `100%`)
  - **Sync Text Speed to Voice** (`Off` / `On`)
  - **Fade-out on Skip** (`0–400 ms`, default `150 ms`)
  - **Log Dialogue Pages** (`Off` / `On`, prints `[voice-over]` lines via `OSReport`)
- **Cemu build & voice-pack tooling**:
  - `python tools/build.py cemu` and `python tools/build.py cemu-release` (no `ZeldaWWHDRecomp` SDK required).
  - `python tools/voicepack.py --cemu-pack <DIR> --cemu-name <NAME>` to produce standalone companion Cemu voice-pack graphic packs using the exact same `.wwv` + `voices.idx` format.
  - Automated validation tests in `tests/test_cemu_patch.py` verifying `rules.txt`, USA→EU address mapping, generated `patch_voiceover.asm` labels/imports, and `--cemu-pack` output.
- Documentation updates for Cemu installation, building, and voice-pack layout in `README.md`, `README.ru.md`, and `docs/format.md`.

### Changed
- Release archives are now versioned and platform-tagged: `voice-over-v<version>-recomp.zip` and `voice-over-v<version>-cemu.zip`, accompanied by a combined `checksums.txt`.

### Fixed
- Smooth fade-out ramp to zero volume in Cemu (`cemu_heartbeat` now stops after the final ramp frame reaches `0` instead of cutting off one step early).

### Compatibility & Upgrade Notes
- **ZeldaWWHDRecomp:** Built against guest SDK `v0.6.3` (supports `v0.5.2+`). When upgrading the port to `v0.6.3`, re-run **Setup** for **Voice-over** in **Settings → Mods** to rebuild your local `voice-over.dll`. Your `Data/voice-over/` files do not need to be changed.
- **Cemu:** Verified live on **Cemu 2.6** (EU `BCZP01`). Both **Voice-over** and companion voice-pack graphic packs should be enabled together in **Options → Graphic packs → The Legend of Zelda: The Wind Waker HD → Mods**.

**Full Changelog:** https://github.com/valentderah/wwhd-voice-over/compare/v0.1.0...v0.2.0

## [v0.1.0] — 2026-12-29

### Added
- Initial release of the language-agnostic voice-over guest mod for **ZeldaWWHDRecomp** (USA & EU, Mod SDK v2).
- Freestanding C99 core (`src/voice_core.h`) for `.wwv` (48 kHz mono DSP-ADPCM) and `voices.idx` parsing, decoding, text pacing, gain/fade-out, and dialogue page tracking.
- Live in-game options: `volume` (`0–200%`), `sync_text`, `fade_ms` (`0–1000 ms`), and `log_pages`.
- Dialogue script extractor (`tools/extract.py`) supporting USA/EU/JP text packs and voice-pack packer (`tools/voicepack.py`) with caching and validation.
- Automated test suite (`tools/build.py test`) and GitHub Actions CI / tag-release workflow.

**Full Changelog:** https://github.com/valentderah/wwhd-voice-over/commits/v0.1.0
