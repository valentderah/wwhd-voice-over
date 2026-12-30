[English](README.md) | Русский

## Wind Waker HD Voice-over

<p>
  <a href="https://github.com/valentderah/wwhd-voice-over/releases">Релизы</a> ·
  <a href="#установка">Установка</a> ·
  <a href="#пакеты-озвучки">Пакеты озвучки</a> ·
  <a href="https://www.donationalerts.com/r/valentderah">Поддержать проект</a>
</p>

Универсальный мод озвучки для *The Legend of Zelda: The Wind Waker HD* (ПК-порт `ZeldaWWHDRecomp` и эмулятор **Cemu** для Wii U, USA и EU).<br>
Проигрывает аудио по страницам диалога из `voice-over/` без изменения файлов игры. Подгонка скорости печати текста под голос — по желанию.

## Настройки

Все настройки применяются сразу во время игры.

| Настройка | По умолчанию | Описание |
|---|---:|---|
| `volume` | `100` | Громкость голоса (`0–200%`, меняется прямо во время фразы) |
| `sync_text` | `false` | Подгонять скорость печати текста под голос |
| `fade_ms` | `150` | Затухание при пропуске реплики (`0–1000 мс`) |
| `log_pages` | `false` | Писать каждую показанную страницу в лог (`page ... voice yes/no`) |

## Установка

### Вариант 1: Релизный архив

1. Скачайте `voice-over-vX.Y.Z-recomp.zip` из раздела [релизов](https://github.com/valentderah/wwhd-voice-over/releases).
2. В игре откройте **Settings → Mods → More → Install from a file or folder** и выберите `voice-over-vX.Y.Z-recomp.zip`.
3. Включите **Use code mods**, перезапустите игру, выполните setup для **Voice-over** и включите мод.

### Вариант 2: Cemu (эмулятор Wii U, USA и EU)

1. Скачайте `voice-over-vX.Y.Z-cemu.zip` из раздела [релизов](https://github.com/valentderah/wwhd-voice-over/releases) и распакуйте папку `WindWakerHD_VoiceOver/` в `graphicPacks/` вашего Cemu.
2. Установите пакет озвучки любым из двух способов:
   - Распакуйте отдельный графический пак озвучки (например, `WindWakerHD_VoiceOver_Russian/`) в `graphicPacks/` и включите оба пака в Cemu.
   - Либо положите `voices.idx` и `*.wwv` плоско в `WindWakerHD_VoiceOver/content/voice-over/`.
3. В окне **Graphic packs** включите **The Legend of Zelda: The Wind Waker HD → Mods → Voice-over** и выберите настройки (`Voice Volume`, `Sync Text Speed to Voice`, `Fade-out on Skip`, `Log Dialogue Pages`).

### Вариант 3: Сборка из исходников

<details>
<summary>Подробнее</summary>

Зависимости:
- Python 3.10+ и `pip install -r requirements.txt` (`numpy`, `miniaudio`)
- `clang` в `PATH` для хост-тестов ядра (или `CLANG` / `WWHD_TOOLCHAIN`)
- `clang` с таргетом `ppc32` + `ld.lld` (`WWHD_TOOLCHAIN`, `--clang`, `--lld`) и папка порта `ZeldaWWHDRecomp` (`WWHD_PORT`, `--port` или `--sdk` — нужна только для `elf`/`release`)

```powershell
# Запустить все тесты (Python, манифест, Cemu-патч и C-ядро)
python tools/build.py test

# Собрать mod.elf и папку build/voice-over/
python tools/build.py elf --port "<PORT_DIR>"

# Собрать релизный архив build/voice-over-v<version>-recomp.zip (выводит размер и SHA-256)
python tools/build.py release --port "<PORT_DIR>"

# Собрать графический пак Cemu и архив build/voice-over-v<version>-cemu.zip (SDK порта не нужен)
python tools/build.py cemu-release --clang "<PPC_CLANG>" --lld "<LLD>"

# Выгрузить исходники для PR в ZeldaWWHDMods (build/pr/voice-over/)
python tools/build.py pr
```

Спецификация форматов, DSP-ADPCM, хуков и лимитов: [docs/format.md](docs/format.md).

</details>

## Пакеты озвучки

Озвучка распространяется отдельно от мода. Распакуйте файлы `.wwv` и `voices.idx` **плоско в одну папку** (без подпапок):

```text
# ZeldaWWHDRecomp
<PORT_DIR>\data\user\ModManager\Data\voice-over\
  voices.idx
  01404_01.wwv
  03033_01.wwv
  ...

# Cemu (отдельный пак озвучки)
<CEMU_DIR>\graphicPacks\WindWakerHD_VoiceOver_<Name>\
  rules.txt
  content\voice-over\
    voices.idx
    01404_01.wwv
    03033_01.wwv
    ...
```

При обновлении озвучки заменяются только файлы в этой папке — переустанавливать мод не нужно.

<details>
<summary>Собрать свой пакет озвучки</summary>

1. **Узнать ID страниц (`<message>_<page>`):**
   - Выгрузить сценарий из собственного дампа игры (тексты игры в репозитории мода не хранятся):
     ```powershell
     python tools/extract.py --game "<GAME_DIR>" --pack UsEnglish --lang en
     ```
     Поддерживаются паки USA/EU/JP (`UsEnglish`, `EuEnglish`, `EuGerman`, `EuFrench`, `EuItalian`, `EuSpanish`, `JpJapanese`). Создаёт `dialogue/<lang>/voice_lines.csv`, `by_speaker/*.csv` и `needs_review.csv`.
   - Либо включить `log_pages` в настройках мода — игра будет писать ID каждой показанной страницы в лог (`page w 03033_01 chars 0-130 voice no`).

2. **Назвать файлы и упаковать:**

   Положите записи `.wav`, `.mp3`, `.flac` или `.ogg` с именами `<message>_<page>.<ext>` (например, `01404_01.wav`, `03033_01.mp3`) в папку и выполните:

   ```powershell
   # Сразу в локальный порт
   python tools/voicepack.py --audio "<AUDIO_DIR>" --port "<PORT_DIR>"

   # В виде графического пака для Cemu (создаёт rules.txt и content/voice-over/)
   python tools/voicepack.py --audio "<AUDIO_DIR>" --cemu-pack "<OUT_DIR>\WindWakerHD_VoiceOver_Russian" --cemu-name "Russian"

   # В отдельную папку (чтобы заархивировать и раздавать)
   python tools/voicepack.py --audio "<AUDIO_DIR>" --out "<OUT_DIR>"

   # Со сверкой по voice_lines.csv и привязкой к ID языка игры
   python tools/voicepack.py --audio "<AUDIO_DIR>" --lines "dialogue/en/voice_lines.csv" --language 0 --out "<OUT_DIR>"
   ```

   Неизменённые файлы кэшируются; лишние `.wwv` без исходника удаляются. Лимит файла — 1 МиБ (~38 с моно 48 кГц DSP-ADPCM). Спецификация форматов: [docs/format.md](docs/format.md).

</details>

## Лицензия

MIT ([LICENSE](LICENSE)).
