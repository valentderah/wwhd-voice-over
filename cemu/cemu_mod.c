/* Voice-over for Cemu (Wii U): native CafeOS FS + snd_core (AX) DSP-ADPCM playback.
 *
 * Uses the same platform-neutral src/voice_core.h and .wwv / voices.idx format as the
 * ZeldaWWHDRecomp guest mod (src/mod.c). Compiled to PPC32 and converted to patch_voiceover.asm
 * by tools/cemu_patch.py.
 *
 * All game addresses and region-specific globals are resolved via [VoiceOverUSA] / [VoiceOverEU]
 * in patch_voiceover.asm. All CafeOS imports use the import_<rpl>_<symbol> convention and are
 * translated to `bl/b import.<rpl>.<symbol>` by tools/cemu_patch.py.
 */
#include <stdint.h>
#include "voice_core.h"

/* ---- configuration block emitted from rules.txt presets in patch_voiceover.asm ---- */

typedef struct {
    uint32_t volume;     /* 0..200 (%) */
    uint32_t sync_text;  /* 0 or 1 */
    uint32_t fade_ms;    /* 0..1000 (ms) */
    uint32_t log_pages;  /* 0 or 1 */
} vo_cemu_cfg;

extern const vo_cemu_cfg _vo_cfg;

/* ---- region-specific game symbols (defined in [VoiceOverUSA] / [VoiceOverEU]) ---- */

extern uint32_t _vo_game_advance_typing_orig(void* window);
extern uint32_t _vo_game_message_status(void);
extern volatile uint32_t _vo_game_message_core;
extern volatile float _vo_game_only_fast_factor;
extern volatile uint32_t _vo_game_sys_setting;

/* ---- CafeOS imports (translated to import.<rpl>.<symbol> by tools/cemu_patch.py) ---- */

extern void* import_coreinit_MEMGetBaseHeapHandle(uint32_t arena);
extern void* import_coreinit_MEMAllocFromExpHeapEx(void* heap, uint32_t size, int32_t align);
extern int32_t import_coreinit_FSAddClient(void* client, uint32_t err_handling);
extern void import_coreinit_FSInitCmdBlock(void* block);
extern int32_t import_coreinit_FSOpenFile(void* client, void* block, const char* path,
                                          const char* mode, uint32_t* out_handle,
                                          uint32_t err_handling);
extern int32_t import_coreinit_FSGetStatFile(void* client, void* block, uint32_t handle,
                                             void* stat_out, uint32_t err_handling);
extern int32_t import_coreinit_FSReadFile(void* client, void* block, void* dst, uint32_t size,
                                          uint32_t count, uint32_t handle, uint32_t flags,
                                          uint32_t err_handling);
extern int32_t import_coreinit_FSCloseFile(void* client, void* block, uint32_t handle,
                                           uint32_t err_handling);
extern void import_coreinit_DCFlushRange(const void* addr, uint32_t size);
extern void import_coreinit_OSReport(const char* fmt, ...);

extern void* import_snd_core_AXAcquireVoiceEx(uint32_t priority, void* cb, uint32_t user);
extern void import_snd_core_AXFreeVoice(void* vpb);
extern void import_snd_core_AXSetVoiceState(void* vpb, uint16_t state);
extern void import_snd_core_AXSetVoiceType(void* vpb, uint16_t type);
extern void import_snd_core_AXSetVoiceOffsets(void* vpb, const void* offsets);
extern void import_snd_core_AXGetVoiceOffsets(void* vpb, void* offsets);
extern void import_snd_core_AXSetVoiceAdpcm(void* vpb, const void* adpcm);
extern void import_snd_core_AXSetVoiceSrcType(void* vpb, uint32_t type);
extern void import_snd_core_AXSetVoiceSrc(void* vpb, const void* src);
extern void import_snd_core_AXSetVoiceVe(void* vpb, const void* ve);
extern int32_t import_snd_core_AXSetVoiceDeviceMix(void* vpb, uint32_t device, uint32_t index,
                                                   const void* mix);

/* ---- game struct offsets (same across USA & EU; match src/mod.c) ---- */

#define WIN_TYPING_FLAGS    0x50u
#define WIN_CHAR_COUNT      0x90u
#define WIN_TYPING_FRACTION 0x94u
#define WIN_STOP_COUNTS     0xC0u
#define WIN_STOP_INDEX      0xE8u
#define WIN_MESSAGE         0x118u
#define MSG_TEXT            0x22Cu
#define MSG_NUMBER          0x11Cu
#define MSG_TYPING_PAUSE    0x6ACu
#define TEXT_WAIT           0x2u
#define CORE_TYPING_SPEED   0x980u
#define SYS_SETTING_LANG    0x14u
#define TYPING_FAST         1u
#define TYPING_SKIP         2u
#define STOP_SLOTS          10u

/* ---- CafeOS / runtime constants ---- */

#define MEM_BASE_HEAP_MEM2  1u
#define FS_ERROR_FLAG_ALL   0xFFFFFFFFu
#define FS_CLIENT_BYTES     0x1700u
#define FS_CMD_BYTES        0xA80u
#define FS_STAT_BYTES       0x64u
#define FS_STAT_SIZE_OFFSET 0x10u
#define FS_ALIGN            64

#define VPB_STATE_OFFSET    0x04u
#define AX_PRIORITY_MAX     31u
#define AX_SRC_TYPE_LINEAR  1u
#define AX_DEV_TV           0u
#define AX_DEV_DRC          1u
#define AX_SAMPLES_PER_STEP 1067u  /* 32000 Hz / 30 Hz */

#define VOICE_FILE_BYTES    (1024u * 1024u)
#define INDEX_FILE_BYTES    (128u * 1024u)
#define VOICES              2
#define FADE_MAX_MS         1000u

enum { SOURCE_WINDOW = 'w', SOURCE_ONLY = 'o', SOURCE_PICTURE = 'p' };

/* ---- AX parameter structs (big-endian layout) ---- */

typedef struct {
    uint16_t format;
    uint16_t loopFlag;
    uint32_t loopOffset;
    uint32_t endOffset;
    uint32_t currentOffset;
    const void* samples;
} ax_offsets;

typedef struct {
    int16_t a[16];
    uint16_t gain;
    uint16_t predScale;
    int16_t yn1;
    int16_t yn2;
} ax_adpcm;

typedef struct {
    uint16_t ratioHi;
    uint16_t ratioLo;
    uint16_t currentFrac;
    int16_t history[4];
} ax_src;

typedef struct {
    uint16_t volume;
    int16_t delta;
} ax_ve;

typedef struct {
    uint16_t vol;
    int16_t delta;
} ax_ch_mix;

typedef struct {
    void* vpb;
    uint8_t* file;
    vc_wwv wwv;
    uint32_t samples;
    uint32_t cur_vol;
    uint32_t fade_start_vol;
    uint32_t fade_total;
    uint32_t fade_left;
    int fading;
} cemu_voice_slot;

static struct {
    int ready;
    int fs_ok;
    int index_ok;
    uint8_t* fs_client;
    uint8_t* fs_cmd;
    uint8_t* fs_stat;
    uint8_t* index_file;
    vc_index index;
    cemu_voice_slot slots[VOICES];
    vc_tracker page;
    int page_slot;
    int page_source;
    uint32_t page_end;
    int page_typed;
} g;

/* ---- tiny freestanding helpers ---- */

static uint32_t rd32(const void* base, uint32_t offset) {
    return *(const volatile uint32_t*)((const uint8_t*)base + offset);
}
static uint8_t rd8(const void* base, uint32_t offset) {
    return *(const volatile uint8_t*)((const uint8_t*)base + offset);
}
static void wr32(void* base, uint32_t offset, uint32_t value) {
    *(volatile uint32_t*)((uint8_t*)base + offset) = value;
}

static void mem_zero(void* dst, uint32_t n) {
    uint8_t* p = (uint8_t*)dst;
    while (n--) *p++ = 0;
}

static char* put_uint(char* out, uint32_t value, uint32_t digits) {
    char buf[10];
    uint32_t n = 0;
    do {
        buf[n++] = (char)('0' + value % 10u);
        value /= 10u;
    } while (value || n < digits);
    while (n) *out++ = buf[--n];
    return out;
}

static char* put_str(char* out, const char* s) {
    while (*s) *out++ = *s++;
    return out;
}

/* "/vol/content/voice-over/01404_01.wwv" */
static void voice_path(char* out, uint32_t message, uint32_t page) {
    out = put_str(out, "/vol/content/voice-over/");
    out = put_uint(out, message, 5);
    *out++ = '_';
    out = put_uint(out, page, 2);
    out = put_str(out, ".wwv");
    *out = '\0';
}

/* ---- CafeOS FS helper ---- */

static int32_t fs_read_whole(const char* path, uint8_t* dst, uint32_t max_bytes) {
    uint32_t handle = 0;
    uint32_t size;
    uint32_t total = 0;
    int32_t rc;
    if (!g.fs_ok) return -1;
    rc = import_coreinit_FSOpenFile(g.fs_client, g.fs_cmd, path, "r", &handle, FS_ERROR_FLAG_ALL);
    if (rc < 0) return -1;
    mem_zero(g.fs_stat, FS_STAT_BYTES);
    rc = import_coreinit_FSGetStatFile(g.fs_client, g.fs_cmd, handle, g.fs_stat, FS_ERROR_FLAG_ALL);
    size = rc >= 0 ? rd32(g.fs_stat, FS_STAT_SIZE_OFFSET) : 0u;
    if (rc < 0 || size == 0u || size > max_bytes) {
        import_coreinit_FSCloseFile(g.fs_client, g.fs_cmd, handle, FS_ERROR_FLAG_ALL);
        return -1;
    }
    while (total < size) {
        rc = import_coreinit_FSReadFile(g.fs_client, g.fs_cmd, dst + total, 1u, size - total,
                                        handle, 0u, FS_ERROR_FLAG_ALL);
        if (rc <= 0) {
            import_coreinit_FSCloseFile(g.fs_client, g.fs_cmd, handle, FS_ERROR_FLAG_ALL);
            return -1;
        }
        total += (uint32_t)rc;
    }
    import_coreinit_FSCloseFile(g.fs_client, g.fs_cmd, handle, FS_ERROR_FLAG_ALL);
    import_coreinit_DCFlushRange(dst, total);
    return (int32_t)total;
}

/* ---- AX voice helpers ---- */

static uint32_t volume_to_ax(uint32_t vol_pct) {
    if (vol_pct >= 200u) return 0xFFFFu;
    return (vol_pct * 0x8000u) / 100u;
}

static uint32_t samples_to_end_nibble(uint32_t samples) {
    uint32_t last = samples - 1u;
    return (last / VC_FRAME_SAMPLES) * 16u + 2u + (last % VC_FRAME_SAMPLES);
}

static uint32_t nibble_to_samples(uint32_t nib) {
    uint32_t frame = nib >> 4;
    uint32_t pos = nib & 15u;
    return frame * VC_FRAME_SAMPLES + (pos >= 2u ? pos - 2u : 0u);
}

static void stop_slot(cemu_voice_slot* slot) {
    if (slot->vpb) {
        import_snd_core_AXSetVoiceState(slot->vpb, 0);
        import_snd_core_AXFreeVoice(slot->vpb);
        slot->vpb = 0;
    }
    slot->fading = 0;
    slot->fade_left = 0;
    slot->fade_total = 0;
    slot->cur_vol = 0;
    slot->samples = 0;
}

static void fade_slot(cemu_voice_slot* slot) {
    uint32_t ms = _vo_cfg.fade_ms;
    uint32_t steps;
    if (!slot->vpb) return;
    if (ms > FADE_MAX_MS) ms = FADE_MAX_MS;
    if (ms == 0u) {
        stop_slot(slot);
        return;
    }
    steps = (ms + 16u) / 33u;
    if (steps == 0u) steps = 1u;
    if (steps > 31u) steps = 31u;
    if (slot->fading && slot->fade_left <= steps) return;
    slot->fading = 1;
    slot->fade_total = steps;
    slot->fade_left = steps;
    slot->fade_start_vol = slot->cur_vol;
}

static int free_slot(void) {
    int i;
    for (i = 0; i < VOICES; ++i)
        if (!g.slots[i].vpb) return i;
    return g.page_slot == 0 ? 1 : 0;
}

static uint32_t played_samples(const cemu_voice_slot* slot) {
    ax_offsets off;
    uint32_t heard;
    if (!slot->vpb || rd32(slot->vpb, VPB_STATE_OFFSET) == 0u) return slot->samples;
    mem_zero(&off, sizeof off);
    import_snd_core_AXGetVoiceOffsets(slot->vpb, &off);
    heard = nibble_to_samples(off.currentOffset);
    return heard > slot->samples ? slot->samples : heard;
}

/* ---- setup ---- */

static void setup(void) {
    void* heap;
    int32_t n;
    uint32_t lang;
    g.ready = 1;
    g.page_slot = -1;

    heap = import_coreinit_MEMGetBaseHeapHandle(MEM_BASE_HEAP_MEM2);
    if (!heap) {
        import_coreinit_OSReport("[voice-over] MEM2 heap unavailable: voices are off\n");
        return;
    }
    g.fs_client = (uint8_t*)import_coreinit_MEMAllocFromExpHeapEx(heap, FS_CLIENT_BYTES, FS_ALIGN);
    g.fs_cmd = (uint8_t*)import_coreinit_MEMAllocFromExpHeapEx(heap, FS_CMD_BYTES, FS_ALIGN);
    g.fs_stat = (uint8_t*)import_coreinit_MEMAllocFromExpHeapEx(heap, FS_STAT_BYTES, FS_ALIGN);
    g.index_file = (uint8_t*)import_coreinit_MEMAllocFromExpHeapEx(heap, INDEX_FILE_BYTES, FS_ALIGN);
    g.slots[0].file = (uint8_t*)import_coreinit_MEMAllocFromExpHeapEx(heap, VOICE_FILE_BYTES, FS_ALIGN);
    g.slots[1].file = (uint8_t*)import_coreinit_MEMAllocFromExpHeapEx(heap, VOICE_FILE_BYTES, FS_ALIGN);
    if (!g.fs_client || !g.fs_cmd || !g.fs_stat || !g.index_file ||
        !g.slots[0].file || !g.slots[1].file) {
        import_coreinit_OSReport("[voice-over] not enough MEM2 heap: voices are off\n");
        return;
    }
    mem_zero(g.fs_client, FS_CLIENT_BYTES);
    mem_zero(g.fs_cmd, FS_CMD_BYTES);
    if (import_coreinit_FSAddClient(g.fs_client, FS_ERROR_FLAG_ALL) < 0) {
        import_coreinit_OSReport("[voice-over] FSAddClient failed: voices are off\n");
        return;
    }
    import_coreinit_FSInitCmdBlock(g.fs_cmd);
    g.fs_ok = 1;

    n = fs_read_whole("/vol/content/voice-over/voices.idx", g.index_file, INDEX_FILE_BYTES);
    if (n <= 0 || vc_index_parse(g.index_file, (uint32_t)n, &g.index) != 0) {
        import_coreinit_OSReport("[voice-over] no readable voices.idx in /vol/content/voice-over/\n");
        return;
    }
    if (g.index.language != VC_LANGUAGE_ANY) {
        uint32_t setting = _vo_game_sys_setting;
        if (setting != 0u) {
            lang = rd32((const void*)setting, SYS_SETTING_LANG);
            if (lang != g.index.language) {
                import_coreinit_OSReport(
                    "[voice-over] language mismatch (pack %u, game %u): voices are off\n",
                    g.index.language, lang);
                return;
            }
        }
    }
    g.index_ok = 1;
    import_coreinit_OSReport("[voice-over] ready: %u voiced pages (vol %u%%, sync %u, fade %ums)\n",
                             g.index.count, _vo_cfg.volume, _vo_cfg.sync_text, _vo_cfg.fade_ms);
}

/* ---- page playback ---- */

static void start_page(int source, uint32_t message, uint32_t page) {
    char path[64];
    uint32_t samples = 0u;
    int32_t n;
    int i, found;
    uint32_t vol;
    cemu_voice_slot* slot;
    void* vpb;
    ax_offsets off;
    ax_adpcm adpcm;
    ax_src src;
    ax_ve ve;
    ax_ch_mix tv_mix[6][4];
    ax_ch_mix drc_mix[4][4];

    if (g.page_slot >= 0) fade_slot(&g.slots[g.page_slot]);
    g.page_slot = -1;
    if (message > 0xFFFFu || page == 0u || page > 0xFFu) return;
    found = g.index_ok && vc_index_find(&g.index, message, page, &samples);
    g.page_typed = 0;
    if (_vo_cfg.log_pages) {
        import_coreinit_OSReport("[voice-over] page %c %05u_%02u chars %u-%u voice %s\n",
                                 source, message, page, g.page.start, g.page_end,
                                 found ? "yes" : "no");
    }
    if (!found) return;

    i = free_slot();
    slot = &g.slots[i];
    stop_slot(slot); /* halt AX voice before reusing slot->file */

    voice_path(path, message, page);
    n = fs_read_whole(path, slot->file, VOICE_FILE_BYTES);
    if (n <= 0 || vc_wwv_parse(slot->file, (uint32_t)n, &slot->wwv) != 0 ||
        slot->wwv.rate != 48000u || slot->wwv.samples == 0u) {
        import_coreinit_OSReport("[voice-over] unreadable voice file: %s\n", path);
        return;
    }

    vpb = import_snd_core_AXAcquireVoiceEx(AX_PRIORITY_MAX, 0, 0);
    if (!vpb) {
        import_coreinit_OSReport("[voice-over] AXAcquireVoiceEx failed\n");
        return;
    }

    mem_zero(&off, sizeof off);
    off.format = 0u;    /* ADPCM */
    off.loopFlag = 0u;  /* one-shot */
    off.loopOffset = 0u;
    off.endOffset = samples_to_end_nibble(slot->wwv.samples);
    off.currentOffset = 2u;
    off.samples = slot->wwv.data;

    mem_zero(&adpcm, sizeof adpcm);
    for (int k = 0; k < 16; ++k) adpcm.a[k] = slot->wwv.coefs[k];
    adpcm.gain = 0u;
    adpcm.predScale = (uint16_t)slot->wwv.data[0];
    adpcm.yn1 = slot->wwv.hist1;
    adpcm.yn2 = slot->wwv.hist2;

    mem_zero(&src, sizeof src);
    src.ratioHi = 1u;
    src.ratioLo = 0x8000u; /* 48000 / 32000 = 1.5 */

    vol = volume_to_ax(_vo_cfg.volume);
    ve.volume = (uint16_t)vol;
    ve.delta = 0;

    mem_zero(tv_mix, sizeof tv_mix);
    tv_mix[0][0].vol = 0x8000u;
    tv_mix[1][0].vol = 0x8000u;

    mem_zero(drc_mix, sizeof drc_mix);
    drc_mix[0][0].vol = 0x8000u;
    drc_mix[1][0].vol = 0x8000u;

    import_snd_core_AXSetVoiceType(vpb, 0u);
    import_snd_core_AXSetVoiceOffsets(vpb, &off);
    import_snd_core_AXSetVoiceAdpcm(vpb, &adpcm);
    import_snd_core_AXSetVoiceSrcType(vpb, AX_SRC_TYPE_LINEAR);
    import_snd_core_AXSetVoiceSrc(vpb, &src);
    import_snd_core_AXSetVoiceVe(vpb, &ve);
    import_snd_core_AXSetVoiceDeviceMix(vpb, AX_DEV_TV, 0u, tv_mix);
    import_snd_core_AXSetVoiceDeviceMix(vpb, AX_DEV_DRC, 0u, drc_mix);
    import_snd_core_AXSetVoiceState(vpb, 1u);

    slot->vpb = vpb;
    slot->samples = slot->wwv.samples;
    slot->cur_vol = vol;
    slot->fading = 0;
    slot->fade_left = 0;
    slot->fade_total = 0;
    g.page_slot = i;
    g.page_source = source;
}

/* Characters this step should add to a window's page, or -1 to leave typing to the game. */
static int32_t paced_step(int source, void* window) {
    void* message = (void*)rd32(window, WIN_MESSAGE);
    uint32_t number, stop, count, target, heard;
    if (!g.ready) setup();
    if (!message) return -1;
    number = rd32(message, MSG_NUMBER);
    stop = rd32(window, WIN_STOP_INDEX);
    count = rd32(window, WIN_CHAR_COUNT);
    if (vc_track(&g.page, (uint32_t)window, number, stop, count)) {
        g.page_end = stop + 1u < STOP_SLOTS ? rd32(window, WIN_STOP_COUNTS + (stop + 1u) * 4u) : 0u;
        start_page(source, number, stop + 1u);
    }
    if (g.page_slot < 0 || !_vo_cfg.sync_text || g.page_end <= g.page.start ||
        (rd32(window, WIN_TYPING_FLAGS) & TYPING_SKIP)) {
        return -1;
    }
    wr32(message, MSG_TYPING_PAUSE, 0u);
    heard = played_samples(&g.slots[g.page_slot]);
    target = vc_pace(g.page.start, g.page_end, heard, g.slots[g.page_slot].samples);
    if (_vo_cfg.log_pages && !g.page_typed && target >= g.page_end) {
        g.page_typed = 1;
        import_coreinit_OSReport("[voice-over] typed %u chars at %u/%u samples\n",
                                 target, heard, g.slots[g.page_slot].samples);
    }
    return target > count ? (int32_t)(target - count) : 0;
}

/* ---- exported hook entry points (called from trampolines in patch_voiceover.asm) ---- */

uint32_t _vo_hook_advance_typing(void* window) {
    int32_t n = paced_step(SOURCE_WINDOW, window);
    return n < 0 ? _vo_game_advance_typing_orig(window) : (uint32_t)n;
}

void cemu_message_only_typing(void* window) {
    int32_t n = paced_step(SOURCE_ONLY, window);
    float speed;
    uint32_t core;
    void* message;
    void* text;
    if (n < 0) return;
    core = _vo_game_message_core;
    message = (void*)rd32(window, WIN_MESSAGE);
    if (!core || !message) return;
    speed = *(const volatile float*)((const uint8_t*)core + CORE_TYPING_SPEED);
    text = (void*)rd32(message, MSG_TEXT);
    if ((rd32(window, WIN_TYPING_FLAGS) & TYPING_FAST) && text && rd8(text, TEXT_WAIT) == 0u) {
        speed *= _vo_game_only_fast_factor;
    }
    *(volatile float*)((uint8_t*)window + WIN_TYPING_FRACTION) = (float)n + 0.5f - speed;
}

void cemu_on_picture_message(uint32_t number) {
    if (!g.ready) setup();
    g.page.valid = 0;
    g.page.start = 0u;
    g.page_end = 0u;
    start_page(SOURCE_PICTURE, number, 1u);
}

void cemu_heartbeat(void* core) {
    int i;
    (void)core;
    if (!g.ready) setup();
    if (g.page_slot >= 0 && g.page_source != SOURCE_PICTURE && _vo_game_message_status() == 0u) {
        fade_slot(&g.slots[g.page_slot]);
        g.page_slot = -1;
        g.page.valid = 0;
        if (_vo_cfg.log_pages) {
            import_coreinit_OSReport("[voice-over] window closed: voice fades\n");
        }
    }
    for (i = 0; i < VOICES; ++i) {
        cemu_voice_slot* slot = &g.slots[i];
        if (!slot->vpb) continue;
        if (rd32(slot->vpb, VPB_STATE_OFFSET) == 0u) {
            stop_slot(slot);
            if (g.page_slot == i) g.page_slot = -1;
            continue;
        }
        if (slot->fading) {
            if (slot->fade_left == 0u) {
                stop_slot(slot);
                if (g.page_slot == i) g.page_slot = -1;
            } else {
                uint32_t next_vol;
                int32_t delta;
                ax_ve ve;
                --slot->fade_left;
                next_vol = (slot->fade_start_vol * slot->fade_left) / slot->fade_total;
                delta = -((int32_t)(slot->cur_vol - next_vol) / (int32_t)AX_SAMPLES_PER_STEP);
                if (delta < -32768) delta = -32768;
                if (delta > 32767) delta = 32767;
                ve.volume = (uint16_t)slot->cur_vol;
                ve.delta = (int16_t)delta;
                import_snd_core_AXSetVoiceVe(slot->vpb, &ve);
                slot->cur_vol = next_vol;
            }
        }
    }
}

