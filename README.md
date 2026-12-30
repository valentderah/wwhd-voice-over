English | [Русский](README.ru.md)

# Wind Waker HD Voice-over

[Releases](https://github.com/valentderah/wwhd-voice-over/releases) · [Support Project](https://www.donationalerts.com/r/valentderah)

Dialogue voice-over mod for *The Legend of Zelda: The Wind Waker HD* (**ZeldaWWHDRecomp** and **Cemu**, USA & EU). Plays per-page audio without modifying game files, with optional text-speed syncing.

## Install

Voice packs (`.wwv` + `voices.idx`) are separate from the mod and work on both platforms.

### ZeldaWWHDRecomp

1. Install `voice-over-vX.Y.Z-recomp.zip` via **Settings → Mods → More → Install from a file or folder**.
2. Enable **Use code mods**, restart, run **Setup** for **Voice-over**, and turn it on.
3. Extract your voice pack flat into `<PORT_DIR>\data\user\ModManager\Data\voice-over\`.

### Cemu

1. Extract `voice-over-vX.Y.Z-cemu.zip` (`WindWakerHD_VoiceOver\`) into `graphicPacks\`.
2. Extract a voice pack into `graphicPacks\` (or drop `.wwv` + `voices.idx` into `WindWakerHD_VoiceOver\content\voice-over\`).
3. Enable both under **Options → Graphic packs → The Legend of Zelda: The Wind Waker HD → Mods**.

## Options

Live in-game in **ZeldaWWHDRecomp**; graphic pack presets in **Cemu**.

| Option | Default | Description |
|---|---:|---|
| `volume` | `100` | Voice volume (`0–200%`) |
| `sync_text` | `false` | Pace text to match the voice |
| `fade_ms` | `150` | Skip fade-out (`0–1000 ms`, `0–400 ms` in Cemu) |
| `log_pages` | `false` | Log displayed page IDs (`page ... voice yes/no`) |

<details>
<summary>Create a voice pack / Build from source</summary>

```powershell
# Extract dialogue IDs from your own game dump (UsEnglish, EuEnglish, EuGerman, EuFrench, EuItalian, EuSpanish, JpJapanese)
python tools/extract.py --game "<GAME_DIR>" --pack UsEnglish --lang en

# Pack .wav/.mp3/.flac/.ogg files named <message>_<page>.<ext> (1 MiB / ~38 s limit)
python tools/voicepack.py --audio "<AUDIO_DIR>" --port "<PORT_DIR>"
python tools/voicepack.py --audio "<AUDIO_DIR>" --cemu-pack "<OUT_DIR>\WindWakerHD_VoiceOver_English" --cemu-name "English"
python tools/voicepack.py --audio "<AUDIO_DIR>" --lines "dialogue/en/voice_lines.csv" --language 0 --out "<OUT_DIR>"

# Build & test (Python 3.10+, pip install -r requirements.txt, ppc32 clang + ld.lld; --port only needed for release)
python tools/build.py test
python tools/build.py release --port "<PORT_DIR>"
python tools/build.py cemu-release --clang "<PPC_CLANG>" --lld "<LLD>"
python tools/build.py pr
```

Format spec, DSP-ADPCM, hooks, and limits: [docs/format.md](docs/format.md).

</details>
