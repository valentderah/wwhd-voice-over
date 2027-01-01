/* Voice-over: plays a recorded voice for each dialogue page and types the page at its pace.
 *
 * Where the game shows dialogue (public HD decompilation, USA addresses; the port maps them for EU):
 *   - talk and event windows (d/hd_msg_window_base.cpp, d/hd_screen_msg_window_event.cpp) ask
 *     advanceTyping 0x026FCB00 how many characters to add in this logic step. It is replaced.
 *   - the message-only screen (d/hd_screen_msg_only.cpp) types inline in its open state's update
 *     0x026AEFF4. An entry hook sets its typing fraction so that the step adds what the voice needs.
 *   - the opening's picture story (d/hd_screen_opening.cpp) shows each caption whole:
 *     startPictureMessage 0x026BE620 sets it through setNumber 0x025F6B18. The voice starts with it.
 * All three windows keep the typing state at the same offsets (WIN_* below).
 * dMesg_core_c::update 0x025F77B0 runs once per logic step from the title screen on; it feeds the
 * PCM streams. Formats, decoding, pacing and fades are src/voice_core.h.
 */
#include "wwhd_guest.h"
#include "voice_core.h"

#define WIN_TYPING_FLAGS 0x50
#define WIN_CHAR_COUNT 0x90
#define WIN_TYPING_FRACTION 0x94
#define WIN_STOP_COUNTS 0xC0
#define WIN_STOP_INDEX 0xE8
#define WIN_MESSAGE 0x118
#define MSG_TEXT 0x22C
#define MSG_NUMBER 0x11C
#define MSG_TYPING_PAUSE 0x6AC
#define TEXT_WAIT 0x2
#define CORE_TYPING_SPEED 0x980
#define TYPING_FAST 1u
#define TYPING_SKIP 2u
#define STOP_SLOTS 10u

/* Opening screen & layout pane visibility offsets (ext/hddecomp hd_screen_opening.h, hd_parts_lyt.h) */
#define OPENING_TEXTBOX 0x60
#define OPENING_FINISHED 0x88
#define OPENING_SKIP 0x89
#define PANE_PARENT 0x0C
#define PANE_FLAGS 0x44
#define PANE_ALPHA 0x45
#define PICTURE_ALPHA_THRESHOLD 8u

#define VOICE_FILE_BYTES (1024u * 1024u)
#define INDEX_FILE_BYTES (128u * 1024u)
#define QUEUE_TARGET 4800u  /* 100 ms queued: a fade starts almost at once */
#define VOICES 2
#define SAMPLES_PER_MS 48u
#define FADE_MAX_MS 1000u

enum { SOURCE_WINDOW = 'w', SOURCE_ONLY = 'o', SOURCE_PICTURE = 'p' };

WWHD_GAME_ORIGINAL(0x026FCB00, u32, advance_typing_original, (void* window));
WWHD_GAME_FUNC(0x025F795C, u32, message_status, (void));
#define MESSAGE_CORE WWHD_GAME_DATA(0x101F4B5C, u32)
#define ONLY_FAST_FACTOR WWHD_GAME_DATA(0x100FD0A8, f32)

typedef struct {
    s32 stream;
    vc_voice voice;
    vc_wwv wwv;
    u8* file;
    u32 submitted, samples;
} voice_slot;

static struct {
    int ready, index_ok, sync_text, log_pages;
    u32 volume, fade_samples;
    unsigned long long opt_rev_vol, opt_rev_sync, opt_rev_fade, opt_rev_log;
    unsigned long long epoch;
    u8* index_file;
    vc_index index;
    voice_slot slots[VOICES];
    vc_tracker page;
    int page_slot;   /* the slot voicing the current page, or -1 */
    int page_source; /* SOURCE_*: a window's page ends when the window closes */
    u32 page_end;
    int page_typed;  /* the page's last character is shown (logged once) */
    int in_picture_message;
    void* picture_screen;
    u32 pending_picture_msg;
    u32 pending_picture_wait;
} g;

static u32 rd32(const void* base, u32 offset) { return *(const volatile u32*)((const u8*)base + offset); }
static u8 rd8(const void* base, u32 offset) { return *(const volatile u8*)((const u8*)base + offset); }
static void wr32(void* base, u32 offset, u32 value) { *(volatile u32*)((u8*)base + offset) = value; }

static char* put_uint(char* out, u32 value, u32 digits) {
    char buf[10];
    u32 n = 0;
    do { buf[n++] = (char)('0' + value % 10); value /= 10; } while (value || n < digits);
    while (n) *out++ = buf[--n];
    return out;
}

/* "01404_01.wwv" */
static void voice_name(char* out, u32 message, u32 page) {
    out = put_uint(out, message, 5);
    *out++ = '_';
    out = put_uint(out, page, 2);
    memcpy(out, ".wwv", 5);
}

static void log_page(int source, u32 message, u32 page, u32 start, u32 end, int voiced) {
    char line[128], *p = line;
    memcpy(p, "page ", 5);
    p += 5;
    *p++ = (char)source;
    *p++ = ' ';
    p = put_uint(p, message, 5);
    *p++ = '_';
    p = put_uint(p, page, 2);
    memcpy(p, " chars ", 7);
    p += 7;
    p = put_uint(p, start, 1);
    *p++ = '-';
    p = put_uint(p, end, 1);
    memcpy(p, voiced ? " voice yes" : " voice no", voiced ? 11 : 10);
    wwhd_log(line);
}

static void log_typed(u32 count, u32 heard, u32 samples) {
    char line[128], *p = line;
    memcpy(p, "typed ", 6);
    p = put_uint(p + 6, count, 1);
    memcpy(p, " chars at ", 10);
    p = put_uint(p + 10, heard, 1);
    *p++ = '/';
    p = put_uint(p, samples, 1);
    memcpy(p, " samples, step ", 15);
    p = put_uint(p + 15, (u32)wwhd_logic_step(), 1);
    *p = 0;
    wwhd_log(line);
}

static u32 config_u32(const char* id, int fallback) {
    int value = wwhd_config_int(id, fallback);
    return value > 0 ? (u32)value : 0u;
}

static u32 config_fade_samples(void) {
    u32 ms = config_u32("fade_ms", 150);
    if (ms > FADE_MAX_MS) ms = FADE_MAX_MS;
    return ms * SAMPLES_PER_MS;
}

static void read_options(void) {
    g.volume = config_u32("volume", 100);
    g.fade_samples = config_fade_samples();
    g.sync_text = wwhd_config_bool("sync_text", 0);
    g.log_pages = wwhd_config_bool("log_pages", 0);
    g.opt_rev_vol = wwhd_config_changed("volume");
    g.opt_rev_sync = wwhd_config_changed("sync_text");
    g.opt_rev_fade = wwhd_config_changed("fade_ms");
    g.opt_rev_log = wwhd_config_changed("log_pages");
}

static void refresh_options(void) {
    unsigned long long rev;
    int i;
    rev = wwhd_config_changed("volume");
    if (rev != g.opt_rev_vol) {
        g.opt_rev_vol = rev;
        g.volume = config_u32("volume", 100);
        for (i = 0; i < VOICES; ++i) vc_voice_set_gain(&g.slots[i].voice, g.volume);
    }
    rev = wwhd_config_changed("sync_text");
    if (rev != g.opt_rev_sync) {
        g.opt_rev_sync = rev;
        g.sync_text = wwhd_config_bool("sync_text", 0);
    }
    rev = wwhd_config_changed("fade_ms");
    if (rev != g.opt_rev_fade) {
        g.opt_rev_fade = rev;
        g.fade_samples = config_fade_samples();
    }
    rev = wwhd_config_changed("log_pages");
    if (rev != g.opt_rev_log) {
        g.opt_rev_log = rev;
        g.log_pages = wwhd_config_bool("log_pages", 0);
    }
}

static void setup(void) {
    s32 n;
    u32 language = 0;
    g.ready = 1;
    g.page_slot = -1;
    read_options();
    g.epoch = wwhd_audio_epoch();
    g.index_file = wwhd_malloc(INDEX_FILE_BYTES);
    g.slots[0].file = wwhd_malloc(VOICE_FILE_BYTES);
    g.slots[1].file = wwhd_malloc(VOICE_FILE_BYTES);
    if (!g.index_file || !g.slots[0].file || !g.slots[1].file) {
        wwhd_log("not enough heap: voices are off");
        return;
    }
    n = wwhd_file_read("voices.idx", g.index_file, INDEX_FILE_BYTES);
    if (n <= 0 || vc_index_parse(g.index_file, (u32)n, &g.index) != 0) {
        wwhd_log("no readable voices.idx in the mod's data folder: voices are off");
        return;
    }
    if (g.index.language != VC_LANGUAGE_ANY &&
        (!wwhd_setting_get("game.language", WWHD_SETTING_U32, &language, sizeof language) || language != g.index.language)) {
        wwhd_log_int("the voices are for another game language, voices are off; their language", (int)g.index.language);
        return;
    }
    g.index_ok = 1;
    wwhd_log_int("voiced pages", (int)g.index.count);
}

static int free_slot(void) {
    int i;
    for (i = 0; i < VOICES; ++i)
        if (!vc_voice_active(&g.slots[i].voice)) return i;
    return g.page_slot == 0 ? 1 : 0;
}

static void close_slot_stream(voice_slot* slot) {
    if (slot->stream > 0) wwhd_audio_close((u32)slot->stream);
    slot->stream = 0;
    slot->submitted = 0;
}

static void start_page(int source, u32 message, u32 page) {
    char name[32];
    u32 samples = 0;
    s32 n;
    int i, found;
    voice_slot* slot;
    if (g.page_slot >= 0) vc_voice_fade(&g.slots[g.page_slot].voice, g.fade_samples);
    g.page_slot = -1;
    if (message > 0xFFFFu || page == 0u || page > 0xFFu) return;
    found = g.index_ok && vc_index_find(&g.index, message, page, &samples);
    g.page_typed = 0;
    if (g.log_pages) log_page(source, message, page, g.page.start, g.page_end, found);
    if (!found) return;
    i = free_slot();
    slot = &g.slots[i];
    close_slot_stream(slot);
    voice_name(name, message, page);
    n = wwhd_file_read(name, slot->file, VOICE_FILE_BYTES);
    if (n <= 0 || vc_wwv_parse(slot->file, (u32)n, &slot->wwv) != 0 || slot->wwv.rate != 48000) {
        wwhd_log("unreadable voice file:");
        wwhd_log(name);
        return;
    }
    vc_voice_start(&slot->voice, &slot->wwv, g.volume);
    slot->submitted = 0;
    slot->samples = slot->wwv.samples;
    g.page_slot = i;
    g.page_source = source;
}

static u32 played(const voice_slot* slot) {
    s32 free_frames = slot->stream > 0 ? wwhd_audio_available((u32)slot->stream) : WWHD_AUDIO_INVALID;
    u32 queued = free_frames >= 0 ? WWHD_AUDIO_CAPACITY - (u32)free_frames : 0;
    return slot->submitted > queued ? slot->submitted - queued : 0;
}

static void feed(voice_slot* slot) {
    static short chunk[WWHD_AUDIO_MAX_SUBMIT];
    s32 free_frames;
    if (!vc_voice_active(&slot->voice)) {
        if (slot->stream > 0) {
            free_frames = wwhd_audio_available((u32)slot->stream);
            if (free_frames < 0 || (u32)free_frames >= WWHD_AUDIO_CAPACITY) close_slot_stream(slot);
        }
        return;
    }
    if (slot->stream <= 0) {
        slot->stream = wwhd_audio_open(48000, 1);
        if (slot->stream <= 0) return;  /* busy or no quota: again next step */
    }
    free_frames = wwhd_audio_available((u32)slot->stream);
    while (free_frames >= 0 && WWHD_AUDIO_CAPACITY - (u32)free_frames < QUEUE_TARGET) {
        u32 want = QUEUE_TARGET - (WWHD_AUDIO_CAPACITY - (u32)free_frames), got;
        s32 accepted;
        if (want > WWHD_AUDIO_MAX_SUBMIT) want = WWHD_AUDIO_MAX_SUBMIT;
        got = vc_voice_render(&slot->voice, (int16_t*)chunk, want);
        if (!got) return;
        accepted = wwhd_audio_submit((u32)slot->stream, chunk, got, 1);
        if (accepted < 0) return;
        slot->submitted += (u32)accepted;
        free_frames -= accepted;
    }
}

/* The characters this step should add to a window's page, or -1 to leave typing to the game. */
static s32 paced_step(int source, void* window) {
    void* message = (void*)rd32(window, WIN_MESSAGE);
    u32 number, stop, count, target, heard;
    if (!g.ready) setup();
    if (!message) return -1;
    number = rd32(message, MSG_NUMBER);
    stop = rd32(window, WIN_STOP_INDEX);
    count = rd32(window, WIN_CHAR_COUNT);
    if (vc_track(&g.page, (u32)window, number, stop, count)) {
        g.page_end = stop + 1 < STOP_SLOTS ? rd32(window, WIN_STOP_COUNTS + (stop + 1) * 4) : 0u;
        start_page(source, number, stop + 1);
    }
    if (g.page_slot < 0 || !g.sync_text || g.page_end <= g.page.start ||
        (rd32(window, WIN_TYPING_FLAGS) & TYPING_SKIP)) return -1;
    wr32(message, MSG_TYPING_PAUSE, 0);  /* the recording has its own pauses */
    heard = played(&g.slots[g.page_slot]);
    target = vc_pace(g.page.start, g.page_end, heard, g.slots[g.page_slot].samples);
    if (g.log_pages && !g.page_typed && target >= g.page_end) {
        g.page_typed = 1;
        log_typed(target, heard, g.slots[g.page_slot].samples);
    }
    return target > count ? (s32)(target - count) : 0;
}

WWHD_REPLACE(0x026FCB00, u32, advance_typing, (void* window)) {
    s32 n = paced_step(SOURCE_WINDOW, window);
    return n < 0 ? advance_typing_original(window) : (u32)n;
}

WWHD_HOOK(0x026AEFF4, message_only_typing, (void* window)) {
    s32 n = paced_step(SOURCE_ONLY, window);
    f32 speed;
    u32 core;
    void* message;
    void* text;
    if (n < 0) return;
    /* the update adds speed (times the fast factor while the fast flag is on) to the fraction and
     * types its whole part: start it so that the whole part is n */
    core = MESSAGE_CORE;
    message = (void*)rd32(window, WIN_MESSAGE);
    if (!core || !message) return;
    speed = *(const volatile f32*)((const u8*)core + CORE_TYPING_SPEED);
    text = (void*)rd32(message, MSG_TEXT);
    if ((rd32(window, WIN_TYPING_FLAGS) & TYPING_FAST) && text && rd8(text, TEXT_WAIT) == 0) speed *= ONLY_FAST_FACTOR;
    *(volatile f32*)((u8*)window + WIN_TYPING_FRACTION) = (f32)n + 0.5f - speed;
}

static int picture_text_visible(const void* screen) {
    const void* pane;
    int depth;
    if (!screen) return 0;
    pane = (const void*)rd32(screen, OPENING_TEXTBOX);
    if (!pane) return 0;
    for (depth = 0; pane && depth < 8; ++depth) {
        if (!(rd8(pane, PANE_FLAGS) & 1u) || rd8(pane, PANE_ALPHA) < PICTURE_ALPHA_THRESHOLD)
            return 0;
        pane = (const void*)rd32(pane, PANE_PARENT);
    }
    return 1;
}

WWHD_HOOK(0x026BE5B4, opening_destroy, (void* screen, u32 flags)) {
    (void)flags;
    if (screen == g.picture_screen) {
        g.picture_screen = 0;
        g.pending_picture_msg = 0;
        g.pending_picture_wait = 0;
        if (g.page_slot >= 0 && g.page_source == SOURCE_PICTURE) {
            vc_voice_fade(&g.slots[g.page_slot].voice, g.fade_samples);
            g.page_slot = -1;
            g.page.valid = 0;
        }
    }
}

WWHD_HOOK(0x026BE620, picture_message_begin, (void* screen)) {
    g.in_picture_message = 1;
    g.picture_screen = screen;
}

WWHD_HOOK_RETURN(0x026BE620, picture_message_end, (void* screen)) {
    (void)screen;
    g.in_picture_message = 0;
}

WWHD_HOOK(0x025F6B18, message_set, (void* text, u32 number, void* sound_position)) {
    (void)text;
    (void)sound_position;
    if (!g.in_picture_message) return;
    if (!g.ready) setup();
    if (g.page_slot >= 0) vc_voice_fade(&g.slots[g.page_slot].voice, g.fade_samples);
    g.page_slot = -1;
    g.page.valid = 0;
    g.page.start = g.page_end = 0;
    if (g.picture_screen) {
        /* Defer playback until T_Msg_00 actually fades in (avoids voice starting before caption). */
        g.pending_picture_msg = number;
        g.pending_picture_wait = 1;
    } else {
        g.pending_picture_msg = 0;
        start_page(SOURCE_PICTURE, number, 1);
    }
}

WWHD_HOOK(0x025F77B0, heartbeat, (void* core)) {
    int i;
    unsigned long long epoch;
    (void)core;
    if (!g.ready) setup();
    refresh_options();
    epoch = wwhd_audio_epoch();
    if (epoch != g.epoch) {  /* a state load or a device change dropped every stream */
        g.epoch = epoch;
        for (i = 0; i < VOICES; ++i) {
            g.slots[i].stream = 0;
            vc_voice_fade(&g.slots[i].voice, 0);
        }
        g.page_slot = -1;
        g.page.valid = 0;
        g.pending_picture_msg = 0;
        g.pending_picture_wait = 0;
    }
    if (g.pending_picture_msg != 0) {
        if (!g.picture_screen || rd8(g.picture_screen, OPENING_FINISHED) || rd8(g.picture_screen, OPENING_SKIP)) {
            g.pending_picture_msg = 0;
            g.pending_picture_wait = 0;
        } else if (g.pending_picture_wait > 0) {
            g.pending_picture_wait--;
        } else if (picture_text_visible(g.picture_screen)) {
            u32 msg = g.pending_picture_msg;
            g.pending_picture_msg = 0;
            start_page(SOURCE_PICTURE, msg, 1);
        }
    }
    if (g.page_slot >= 0 && g.page_source != SOURCE_PICTURE && message_status() == 0) {  /* the window closed */
        vc_voice_fade(&g.slots[g.page_slot].voice, g.fade_samples);
        g.page_slot = -1;
        g.page.valid = 0;
        if (g.log_pages) wwhd_log("window closed: voice fades");
    }
    for (i = 0; i < VOICES; ++i) feed(&g.slots[i]);
}
