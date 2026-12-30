[English](README.md) | Русский

# Wind Waker HD Voice-over

[Релизы](https://github.com/valentderah/wwhd-voice-over/releases) · [Поддержать проект](https://www.donationalerts.com/r/valentderah)

Мод озвучки диалогов для *The Legend of Zelda: The Wind Waker HD* (**ZeldaWWHDRecomp** и **Cemu**, USA и EU). Проигрывает аудио постранично без изменения файлов игры, с опциональной подгонкой скорости текста.

## Установка

Пакеты озвучки (`.wwv` + `voices.idx`) распространяются отдельно и подходят для обеих платформ.

### ZeldaWWHDRecomp

1. Установите `voice-over-vX.Y.Z-recomp.zip` через **Settings → Mods → More → Install from a file or folder**.
2. Включите **Use code mods**, перезапустите игру, выполните **Setup** для **Voice-over** и включите мод.
3. Распакуйте пакет озвучки плоско в `<PORT_DIR>\data\user\ModManager\Data\voice-over\`.

### Cemu

1. Распакуйте `voice-over-vX.Y.Z-cemu.zip` (`WindWakerHD_VoiceOver\`) в `graphicPacks\`.
2. Распакуйте пакет озвучки в `graphicPacks\` (или положите `.wwv` + `voices.idx` в `WindWakerHD_VoiceOver\content\voice-over\`).
3. Включите оба пака в **Options → Graphic packs → The Legend of Zelda: The Wind Waker HD → Mods**.

## Настройки

В **ZeldaWWHDRecomp** применяются на лету; в **Cemu** — через пресеты графического пака.

| Настройка | По умолчанию | Описание |
|---|---:|---|
| `volume` | `100` | Громкость голоса (`0–200%`) |
| `sync_text` | `false` | Подгонять скорость текста под голос |
| `fade_ms` | `150` | Затухание при пропуске (`0–1000 мс`, в Cemu `0–400 мс`) |
| `log_pages` | `false` | Логировать ID показанных страниц (`page ... voice yes/no`) |

<details>
<summary>Создать пакет озвучки / Сборка из исходников</summary>

```powershell
# Выгрузить ID диалогов из своего дампа игры (UsEnglish, EuEnglish, EuGerman, EuFrench, EuItalian, EuSpanish, JpJapanese)
python tools/extract.py --game "<GAME_DIR>" --pack UsEnglish --lang en

# Упаковать .wav/.mp3/.flac/.ogg с именами <message>_<page>.<ext> (лимит 1 МиБ / ~38 с)
python tools/voicepack.py --audio "<AUDIO_DIR>" --port "<PORT_DIR>"
python tools/voicepack.py --audio "<AUDIO_DIR>" --cemu-pack "<OUT_DIR>\WindWakerHD_VoiceOver_Russian" --cemu-name "Russian"
python tools/voicepack.py --audio "<AUDIO_DIR>" --lines "dialogue/en/voice_lines.csv" --language 0 --out "<OUT_DIR>"

# Сборка и тесты (Python 3.10+, pip install -r requirements.txt, ppc32 clang + ld.lld; --port нужен только для release)
python tools/build.py test
python tools/build.py release --port "<PORT_DIR>"
python tools/build.py cemu-release --clang "<PPC_CLANG>" --lld "<LLD>"
python tools/build.py pr
```

Форматы, DSP-ADPCM, хуки и лимиты: [docs/format.md](docs/format.md).

</details>
