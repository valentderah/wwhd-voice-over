# Wind Waker HD Voice-over (Cemu Graphic Pack)

Supports **The Legend of Zelda: The Wind Waker HD** **USA** (`0005000010143500`, CRC `0x475BD29F`) and **EU** (`0005000010143600`, CRC `0xB7E748DE`) on Cemu 1.17+ / 2.x.

## Installation

1. Copy the `WindWakerHD_VoiceOver/` folder into your Cemu `graphicPacks/` folder (for example `%APPDATA%\Cemu\graphicPacks\`).
2. Install a voice pack using **either** method:
   - **Recommended (separate pack):** copy the voice pack graphic pack folder (e.g. `WindWakerHD_VoiceOver_Russian/`) into `graphicPacks/` and enable both **Voice-over** and **Voice-over (Russian)** in Cemu's Graphic Packs window.
   - **Single folder:** drop `voices.idx` and all `*.wwv` files flat into `WindWakerHD_VoiceOver/content/voice-over/`.
3. Open **Options → Graphic packs → The Legend of Zelda: The Wind Waker HD → Mods → Voice-over**, enable the pack, and pick your presets:
   - **Voice Volume** (`25%–200%`, default `100%`)
   - **Sync Text Speed to Voice** (`Off` / `On`)
   - **Fade-out on Skip** (`0–400 ms`, default `150 ms`)
   - **Log Dialogue Pages** (`Off` / `On`, prints `[voice-over]` lines via `OSReport`)
4. Launch the game. No game files are modified.

## Updating a voice pack

Replace only the voice pack graphic pack (or the files inside `content/voice-over/`). The engine pack does not need to be reinstalled.

