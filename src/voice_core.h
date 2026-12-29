/* voice_core.h: the platform-neutral core of the voice-over mod.
 *
 * Freestanding C99 (only <stdint.h>), no allocation, no floating point and no 64-bit division,
 * so the same code builds for the game's 32-bit PowerPC, a host PC and other targets.
 * Formats are specified in docs/format.md; tools/wwv.py is the reference.
 */
#ifndef VOICE_CORE_H
#define VOICE_CORE_H

#include <stdint.h>

#define VC_WWV_HEADER_BYTES 64u
#define VC_INDEX_HEADER_BYTES 16u
#define VC_INDEX_ENTRY_BYTES 12u
#define VC_FRAME_SAMPLES 14u
#define VC_FRAME_BYTES 8u
#define VC_CODEC_DSP_ADPCM 1u
#define VC_LANGUAGE_ANY 0xFFFFFFFFu

#define VC_ERR_MAGIC (-1)
#define VC_ERR_VERSION (-2)
#define VC_ERR_CODEC (-3)
#define VC_ERR_SIZE (-4)

static inline uint32_t vc_be16(const uint8_t* p) { return (uint32_t)p[0] << 8 | p[1]; }
static inline uint32_t vc_be32(const uint8_t* p) {
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

/* ---- .wwv voice file ---- */

typedef struct {
    uint32_t rate, samples, data_bytes;
    int16_t coefs[16];
    int16_t hist1, hist2;
    const uint8_t* data;
} vc_wwv;

static inline int vc_wwv_parse(const uint8_t* file, uint32_t size, vc_wwv* out) {
    uint32_t i;
    if (size < VC_WWV_HEADER_BYTES) return VC_ERR_SIZE;
    if (file[0] != 'W' || file[1] != 'W' || file[2] != 'V' || file[3] != '1') return VC_ERR_MAGIC;
    if (vc_be16(file + 4) != 1) return VC_ERR_VERSION;
    if (file[6] != VC_CODEC_DSP_ADPCM || file[7] != 1) return VC_ERR_CODEC;
    out->rate = vc_be32(file + 8);
    out->samples = vc_be32(file + 12);
    out->data_bytes = vc_be32(file + 16);
    if (out->data_bytes > size - VC_WWV_HEADER_BYTES) return VC_ERR_SIZE;
    if (out->samples > 0u) {
        uint32_t frames = (out->samples - 1u) / VC_FRAME_SAMPLES + 1u;
        if (frames > out->data_bytes / VC_FRAME_BYTES) return VC_ERR_SIZE;
    }
    for (i = 0; i < 16; ++i) out->coefs[i] = (int16_t)vc_be16(file + 20 + i * 2);
    out->hist1 = (int16_t)vc_be16(file + 0x34);
    out->hist2 = (int16_t)vc_be16(file + 0x36);
    out->data = file + VC_WWV_HEADER_BYTES;
    return 0;
}

/* ---- DSP-ADPCM decoder ---- */

typedef struct {
    const vc_wwv* wwv;
    uint32_t pos;
    int32_t h1, h2;
} vc_dsp;

static inline void vc_dsp_init(vc_dsp* d, const vc_wwv* w) {
    d->wwv = w;
    d->pos = 0;
    d->h1 = w->hist1;
    d->h2 = w->hist2;
}

/* Decodes up to `max` samples from the current position; returns how many (0 at the end). */
static inline uint32_t vc_dsp_decode(vc_dsp* d, int16_t* out, uint32_t max) {
    const vc_wwv* w = d->wwv;
    uint32_t n = 0;
    while (n < max && d->pos < w->samples) {
        uint32_t frame = d->pos / VC_FRAME_SAMPLES, i = d->pos - frame * VC_FRAME_SAMPLES;
        const uint8_t* f = w->data + frame * VC_FRAME_BYTES;
        uint32_t predictor = (f[0] >> 4) & 7u, scale = f[0] & 0x0Fu;
        int32_t c1 = w->coefs[predictor * 2], c2 = w->coefs[predictor * 2 + 1];
        for (; i < VC_FRAME_SAMPLES && n < max && d->pos < w->samples; ++i) {
            uint32_t byte = f[1 + i / 2];
            int32_t nibble = (int32_t)((i & 1) ? (byte & 0x0F) : (byte >> 4));
            int32_t value;
            if (nibble >= 8) nibble -= 16;
            value = ((nibble * (1 << scale)) * 2048 + 1024 + c1 * d->h1 + c2 * d->h2) >> 11;
            if (value > 32767) value = 32767;
            if (value < -32768) value = -32768;
            out[n++] = (int16_t)value;
            d->h2 = d->h1;
            d->h1 = value;
            ++d->pos;
        }
    }
    return n;
}

/* ---- voices.idx ---- */

typedef struct {
    const uint8_t* entries;
    uint32_t count, language;
} vc_index;

static inline int vc_index_parse(const uint8_t* file, uint32_t size, vc_index* out) {
    if (size < VC_INDEX_HEADER_BYTES) return VC_ERR_SIZE;
    if (file[0] != 'W' || file[1] != 'W' || file[2] != 'V' || file[3] != 'I') return VC_ERR_MAGIC;
    if (vc_be16(file + 4) != 1) return VC_ERR_VERSION;
    out->count = vc_be16(file + 6);
    out->language = vc_be32(file + 8);
    if (out->count * VC_INDEX_ENTRY_BYTES > size - VC_INDEX_HEADER_BYTES) return VC_ERR_SIZE;
    out->entries = file + VC_INDEX_HEADER_BYTES;
    return 0;
}

/* 1 and the page's sample count when (message, page) has a voice; entries are sorted. */
static inline int vc_index_find(const vc_index* x, uint32_t message, uint32_t page, uint32_t* samples) {
    uint32_t lo = 0, hi = x->count, key = message << 8 | (page & 0xFF);
    while (lo < hi) {
        uint32_t mid = lo + (hi - lo) / 2;
        const uint8_t* e = x->entries + mid * VC_INDEX_ENTRY_BYTES;
        uint32_t k = vc_be16(e) << 8 | e[2];
        if (k == key) {
            *samples = vc_be32(e + 4);
            return 1;
        }
        if (k < key) lo = mid + 1;
        else hi = mid;
    }
    return 0;
}

/* ---- text pacing ---- */

/* Characters that should be visible when `played` of `total` samples have sounded:
 * start + ceil((end - start) * played / total), at most end. */
static inline uint32_t vc_pace(uint32_t start, uint32_t end, uint32_t played, uint32_t total) {
    uint32_t span = end > start ? end - start : 0;
    if (span == 0 || total == 0 || played >= total) return start + span;
    while (total > 1u && played > (0xFFFFFFFFu - total) / span) {
        played >>= 1;
        total >>= 1;
    }
    return start + (span * played + total - 1u) / total;
}

/* ---- a playing voice: decoder + gain + fade-out ---- */

#define VC_GAIN_MAX_PERCENT 200u
#define VC_FADE_MAX_SAMPLES 65535u  /* keeps sample * fade_left inside 32 bits */

typedef struct {
    vc_dsp dsp;
    uint32_t gain_q15, fade_total, fade_left;
    int active, fading;
} vc_voice;

static inline void vc_voice_set_gain(vc_voice* v, uint32_t gain_percent) {
    if (gain_percent > VC_GAIN_MAX_PERCENT) gain_percent = VC_GAIN_MAX_PERCENT;
    v->gain_q15 = gain_percent * 32768u / 100u;
}

static inline void vc_voice_start(vc_voice* v, const vc_wwv* w, uint32_t gain_percent) {
    vc_dsp_init(&v->dsp, w);
    vc_voice_set_gain(v, gain_percent);
    v->fade_total = v->fade_left = 0;
    v->active = 1;
    v->fading = 0;
}

static inline int vc_voice_active(const vc_voice* v) { return v->active; }

/* Fades out over `samples` (0 stops at once); an earlier, shorter fade is kept. */
static inline void vc_voice_fade(vc_voice* v, uint32_t samples) {
    if (!v->active) return;
    if (samples == 0) {
        v->active = 0;
        return;
    }
    if (samples > VC_FADE_MAX_SAMPLES) samples = VC_FADE_MAX_SAMPLES;
    if (v->fading && v->fade_left <= samples) return;
    v->fading = 1;
    v->fade_total = v->fade_left = samples;
}

/* Renders up to `frames` mono samples; returns how many (0 once the voice has ended). */
static inline uint32_t vc_voice_render(vc_voice* v, int16_t* out, uint32_t frames) {
    uint32_t n, i;
    if (!v->active) return 0;
    if (v->fading && frames > v->fade_left) frames = v->fade_left;
    n = vc_dsp_decode(&v->dsp, out, frames);
    for (i = 0; i < n; ++i) {
        int32_t s = (out[i] * (int32_t)v->gain_q15) >> 15;  /* |out| * 65536 fits in 32 bits */
        if (s > 32767) s = 32767;
        if (s < -32768) s = -32768;
        if (v->fading) {
            s = s * (int32_t)v->fade_left / (int32_t)v->fade_total;
            --v->fade_left;
        }
        out[i] = (int16_t)s;
    }
    if (n < frames || (v->fading && v->fade_left == 0)) v->active = 0;
    return n;
}

/* ---- page tracking ---- */

typedef struct {
    uint32_t window, message, stop, last_count, start;
    int valid;
} vc_tracker;

/* 1 when (window, message, stop) is a page not seen just before, or the same page shown again
 * (its character count dropped); `start` is then the count the page starts from. */
static inline int vc_track(vc_tracker* t, uint32_t window, uint32_t message, uint32_t stop, uint32_t count) {
    int fresh = !t->valid || t->window != window || t->message != message || t->stop != stop || count < t->last_count;
    if (fresh) {
        t->window = window;
        t->message = message;
        t->stop = stop;
        t->start = count;
        t->valid = 1;
    }
    t->last_count = count;
    return fresh;
}

#endif
