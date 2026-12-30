# Technical Specification

`wwhd-voice-over` is a language-agnostic voice-over mod for *The Legend of Zelda: The Wind Waker HD*, targeting both the `ZeldaWWHDRecomp` PC port (Mod SDK v2 guest mod) and **Cemu** (Wii U emulator graphic pack, USA & EU). It plays recorded dialogue audio per page without modifying game files.

## Architecture

- **`src/voice_core.h`** — freestanding C99 core (`<stdint.h>` only, no allocation, no floating point, no 64-bit division). Implements `.wwv` and `voices.idx` parsing, DSP-ADPCM decoding, text pacing, gain/fade-out, and page tracking. Tested natively on the host PC via `tests/test_core.c`.
- **`src/mod.c`** — thin Mod SDK v2 layer compiled to 32-bit PowerPC (`mod.elf`) for `ZeldaWWHDRecomp`. Manages the 3 MiB guest heap (two 1 MiB voice buffers so a fading voice and the next voice overlap, plus a 128 KiB index buffer), live options, PCM stream feeding, and game hooks.
- **`cemu/cemu_mod.c`** — thin Wii U / Cemu runtime layer compiled via `tools/cemu_patch.py` into a Cemu graphic pack (`WindWakerHD_VoiceOver/patch_voiceover.asm`). Reads `/vol/content/voice-over/` via CafeOS `coreinit` FS and plays `.wwv` DSP-ADPCM frames natively via `snd_core` (`AX`) at 48 kHz → 32 kHz (`ratio = 1.5`).
- **`tools/cemu_patch.py`** — parses the compiled ELF32PPC object and emits Cemu `.asm` patch groups (`[VoiceOverShared]`, `[VoiceOverUSA]`, `[VoiceOverEU]`) with zero-addend labels and `import.coreinit.*` / `import.snd_core.*` calls.
- **`tools/wwv.py`** — reference Python implementation of `.wwv`, `voices.idx`, and DSP-ADPCM encoding/decoding.
- **`tools/voicepack.py`** — packs recordings (`wav`, `mp3`, `flac`, `ogg`) named `<message>_<page>.<ext>` into `.wwv` files and `voices.idx` (supports `--port`, `--out`, and `--cemu-pack`).

## Binary Formats

All multi-byte integers are **big-endian**.

### `.wwv` voice file

64-byte header followed by packed DSP-ADPCM frames (8 bytes per 14 samples: 1 header byte `(predictor << 4) | scale` + 14 signed 4-bit nibbles, high nibble first).

| Offset | Type | Value |
|---:|---|---|
| `0x00` | `char[4]` | `WWV1` |
| `0x04` | `u16` | version `1` |
| `0x06` | `u8` | codec: `1` = DSP-ADPCM (`0` reserved for PCM s16be) |
| `0x07` | `u8` | channels: `1` (mono) |
| `0x08` | `u32` | sample rate: `48000` |
| `0x0C` | `u32` | sample count |
| `0x10` | `u32` | data bytes: `ceil(samples / 14) * 8` |
| `0x14` | `s16[16]` | 8 predictor coefficient pairs (Q11) |
| `0x34` | `s16, s16` | initial decoder history `hist1`, `hist2` (`0, 0`) |
| `0x38` | `u32` | flags (`0`) |
| `0x3C` | `u32` | reserved (`0`) |

### DSP-ADPCM nibble decoding

For signed 4-bit `nibble` (`-8..7`), predictor pair `(c1, c2)`, and `scale`:

```text
s = clamp16((((nibble << scale) << 11) + 1024 + c1 * h1 + c2 * h2) >> 11)
h2 = h1
h1 = s
```

The C decoder in `src/voice_core.h` and the Python decoder in `tools/wwv.py` match bit-for-bit.

### `voices.idx` index file

16-byte header followed by `count` sorted 12-byte entries ordered by `(message, page)`.

| Section | Offset | Type | Value |
|---|---:|---|---|
| Header | `0x00` | `char[4]` | `WWVI` |
| Header | `0x04` | `u16` | version `1` |
| Header | `0x06` | `u16` | entry `count` |
| Header | `0x08` | `u32` | language code (`0xFFFFFFFF` = any) |
| Header | `0x0C` | `u32` | reserved (`0`) |
| Entry | `+0x00` | `u16` | decimal message ID (MSBT label) |
| Entry | `+0x02` | `u8` | 1-indexed page number (`stop_index + 1`) |
| Entry | `+0x03` | `u8` | flags (`0`) |
| Entry | `+0x04` | `u32` | sample count |
| Entry | `+0x08` | `u32` | reserved (`0`) |

If `language != 0xFFFFFFFF` and does not match the running game's `game.language` setting, the mod logs a warning and stays silent.

## Runtime Hooks & Offsets

`ZeldaWWHDRecomp` automatically maps **USA** addresses when running an **EU** build. Cemu patches explicitly define both `[VoiceOverUSA]` (`0x475BD29F`) and `[VoiceOverEU]` (`0xB7E748DE`).

| USA | EU | Hook | Purpose |
|---|---|---|---|
| `0x026FCB00` | `0x026FD344` | `WWHD_REPLACE` / `b` | `advanceTyping`: standard talk and event dialogue windows |
| `0x026AEFF4` | `0x026AF748` | `WWHD_HOOK` / `b` | Message-only screen inline typing update |
| `0x026BE620` | `0x026BEE64` | `WWHD_HOOK` / `WWHD_HOOK_RETURN` | `startPictureMessage`: tracks opening picture-story captions (`ZeldaWWHDRecomp`); Cemu hooks the `setNumber` call site directly at `+0x68` (`0x026BE688` USA / `0x026BEECC` EU) |
| `0x025F6B18` | `0x025F6AD8` | `WWHD_HOOK` | `setNumber`: starts voice for picture-story captions |
| `0x025F77B0` | `0x025F7770` | `WWHD_HOOK` / `b` | `dMesg_core_c::update`: 30 Hz heartbeat feeding PCM streams / AX fades, window-close fades, and `wwhd_audio_epoch` recovery |

Key `WindowBase` / `WindowMessage` offsets: typing flags `+0x50` (bit 1 fast, bit 2 skip), char count `+0x90`, typing fraction `+0x94`, stop counts `+0xC0`, stop index `+0xE8`, message pointer `+0x118`, message number `+0x11C`, typing pause `+0x6AC`.

## Platform Limits

- Audio sent to the SDK: **48 kHz mono s16 big-endian**, up to 2048 frames per submit, target queue 4800 frames (100 ms) so fades start immediately.
- Maximum `.wwv` file size: **1 MiB** (`wwhd_file_read` reads from offset 0, max 1 MiB per call) ≈ **38 s** of mono 48 kHz DSP-ADPCM (~27 KB/s).
- Guest heap size: **3 MiB** (`guest.heap_size` in `manifest.json`).
