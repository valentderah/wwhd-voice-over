/* Host tests of src/voice_core.h. Run through test_core_vectors.py:
 *   test_core <vector.wwv> <vector.pcm (s16 big-endian, the Python reference decode)> <voices.idx> */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "voice_core.h"

static int failures;
#define CHECK(cond) do { if (!(cond)) { printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); ++failures; } } while (0)

static uint8_t* read_file(const char* path, uint32_t* size) {
    FILE* f = fopen(path, "rb");
    if (!f) { printf("cannot open %s\n", path); exit(2); }
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    uint8_t* data = malloc((size_t)n);
    if (fread(data, 1, (size_t)n, f) != (size_t)n) exit(2);
    fclose(f);
    *size = (uint32_t)n;
    return data;
}

static void put_be32(uint8_t* p, uint32_t v) { p[0] = v >> 24; p[1] = v >> 16; p[2] = v >> 8; p[3] = v; }
static void put_be16(uint8_t* p, uint32_t v) { p[0] = v >> 8; p[1] = v; }

/* A .wwv in memory: predictor 0 = (2048, 0) holds the last sample; the first frame sets it to
 * nibble << scale, every later frame is silent (header 0, nibbles 0). */
static uint32_t held_wwv(uint8_t* out, uint32_t samples, uint32_t nibble, uint32_t scale) {
    uint32_t frames = (samples + 13) / 14, i;
    memset(out, 0, 64 + frames * 8);
    memcpy(out, "WWV1", 4);
    put_be16(out + 4, 1);
    out[6] = 1;
    out[7] = 1;
    put_be32(out + 8, 48000);
    put_be32(out + 12, samples);
    put_be32(out + 16, frames * 8);
    put_be16(out + 20, 2048);
    out[64] = (uint8_t)scale;
    out[65] = (uint8_t)(nibble << 4);
    for (i = 1; i < frames; ++i) out[64 + i * 8] = 0;
    return 64 + frames * 8;
}

static void test_decoder_matches_reference(const char* wwv_path, const char* pcm_path) {
    uint32_t size, ref_size, i, got = 0;
    uint8_t* file = read_file(wwv_path, &size);
    uint8_t* ref = read_file(pcm_path, &ref_size);
    vc_wwv w;
    vc_dsp d;
    int16_t chunk[1000];
    int mismatches = 0;
    CHECK(vc_wwv_parse(file, size, &w) == 0);
    CHECK(w.samples * 2 == ref_size);
    vc_dsp_init(&d, &w);
    for (;;) {
        uint32_t n = vc_dsp_decode(&d, chunk, 997);  /* odd chunk size: frames split across calls */
        if (!n) break;
        for (i = 0; i < n; ++i) {
            int16_t expected = (int16_t)((ref[(got + i) * 2] << 8) | ref[(got + i) * 2 + 1]);
            if (chunk[i] != expected) ++mismatches;
        }
        got += n;
    }
    CHECK(got == w.samples);
    CHECK(mismatches == 0);
    free(file);
    free(ref);
}

static void test_parse_rejects_bad_files(void) {
    static uint8_t file[64 + 8 * 2];
    vc_wwv w;
    uint32_t size = held_wwv(file, 20, 1, 0);
    CHECK(vc_wwv_parse(file, size, &w) == 0);
    CHECK(vc_wwv_parse(file, size - 1, &w) == VC_ERR_SIZE);
    CHECK(vc_wwv_parse(file, 32, &w) == VC_ERR_SIZE);
    file[6] = 0;
    CHECK(vc_wwv_parse(file, size, &w) == VC_ERR_CODEC);
    file[6] = 1;
    file[5] = 2;
    CHECK(vc_wwv_parse(file, size, &w) == VC_ERR_VERSION);
    file[5] = 1;
    file[0] = 'X';
    CHECK(vc_wwv_parse(file, size, &w) == VC_ERR_MAGIC);
    /* Huge sample count must not wrap uint32_t and bypass data_bytes validation. */
    file[0] = 'W';
    put_be32(file + 12, 0xFFFFFFF5u);
    put_be32(file + 16, 0u);
    CHECK(vc_wwv_parse(file, 64, &w) == VC_ERR_SIZE);
}

static void test_decoder_masks_invalid_predictor(void) {
    static uint8_t file[64 + 8];
    int16_t out[14];
    vc_wwv w;
    vc_dsp d;
    memset(file, 0, sizeof file);
    memcpy(file, "WWV1", 4);
    put_be16(file + 4, 1);
    file[6] = 1;
    file[7] = 1;
    put_be32(file + 8, 48000);
    put_be32(file + 12, 14);
    put_be32(file + 16, 8);
    put_be16(file + 20 + 14 * 2, 2048); /* predictor 7 c1 = 2048 */
    file[64] = 0xF0; /* predictor 15, scale 0 -> masked to predictor 7 */
    file[65] = 0x30; /* first nibble = 3 */
    CHECK(vc_wwv_parse(file, sizeof file, &w) == 0);
    vc_dsp_init(&d, &w);
    CHECK(vc_dsp_decode(&d, out, 14) == 14);
    CHECK(out[0] == 3 && out[1] == 3);
}

static void test_index_lookup(const char* idx_path) {
    uint32_t size, samples = 0;
    uint8_t* file = read_file(idx_path, &size);
    vc_index x;
    CHECK(vc_index_parse(file, size, &x) == 0);
    CHECK(x.count == 3);
    CHECK(x.language == 1);
    CHECK(vc_index_find(&x, 60, 1, &samples) == 1 && samples == 100);
    CHECK(vc_index_find(&x, 1404, 1, &samples) == 1 && samples == 218453);
    CHECK(vc_index_find(&x, 26510, 3, &samples) == 1 && samples == 7);
    CHECK(vc_index_find(&x, 1404, 2, &samples) == 0);
    CHECK(vc_index_find(&x, 59, 1, &samples) == 0);
    CHECK(vc_index_parse(file, size - 1, &x) == VC_ERR_SIZE);
    free(file);
}

static void test_pace(void) {
    CHECK(vc_pace(10, 50, 0, 100) == 10);
    CHECK(vc_pace(10, 50, 1, 100) == 11);
    CHECK(vc_pace(10, 50, 50, 100) == 30);
    CHECK(vc_pace(10, 50, 100, 100) == 50);
    CHECK(vc_pace(10, 50, 200, 100) == 50);
    CHECK(vc_pace(0, 300, 1834896, 1834896) == 300);
    CHECK(vc_pace(0, 335, 1834895, 1834896) == 335);
    CHECK(vc_pace(5, 5, 10, 100) == 5);
    CHECK(vc_pace(10, 50, 10, 0) == 50);
    CHECK(vc_pace(10, 10010, 1000000, 2000000) == 5010);
}

static void test_fade_reaches_silence_monotonically(void) {
    static uint8_t file[64 + 8 * 400];
    static int16_t out[6000];
    vc_wwv w;
    vc_voice v;
    uint32_t n, i;
    CHECK(vc_wwv_parse(file, held_wwv(file, 5000, 7, 11), &w) == 0);
    vc_voice_start(&v, &w, 100);
    n = vc_voice_render(&v, out, 100);
    CHECK(n == 100 && out[99] == 14336);
    vc_voice_fade(&v, 480);
    n = vc_voice_render(&v, out, 6000);
    CHECK(n == 480);
    for (i = 1; i < n; ++i) CHECK(out[i] <= out[i - 1]);
    CHECK(out[n - 1] < 100);
    CHECK(!vc_voice_active(&v));
    CHECK(vc_voice_render(&v, out, 10) == 0);
}

static void test_gain_clamps(void) {
    static uint8_t file[64 + 8 * 10];
    int16_t out[20];
    vc_wwv w;
    vc_voice v;
    CHECK(vc_wwv_parse(file, held_wwv(file, 20, 5, 12), &w) == 0);  /* 5 << 12 = 20480 */
    vc_voice_start(&v, &w, 200);
    CHECK(vc_voice_render(&v, out, 20) == 20);
    CHECK(out[5] == 32767);
    vc_voice_start(&v, &w, 50);
    vc_voice_render(&v, out, 20);
    CHECK(out[5] == 10240);
    vc_voice_start(&v, &w, 50);
    vc_voice_render(&v, out, 5);
    CHECK(out[4] == 10240);
    vc_voice_set_gain(&v, 100);
    vc_voice_render(&v, out, 5);
    CHECK(out[0] == 20480);
    vc_voice_set_gain(&v, 300);
    vc_voice_render(&v, out, 5);
    CHECK(out[0] == 32767);
}

static void test_voice_ends_with_its_samples(void) {
    static uint8_t file[64 + 8 * 10];
    int16_t out[64];
    vc_wwv w;
    vc_voice v;
    CHECK(vc_wwv_parse(file, held_wwv(file, 30, 1, 0), &w) == 0);
    vc_voice_start(&v, &w, 100);
    CHECK(vc_voice_render(&v, out, 64) == 30);
    CHECK(!vc_voice_active(&v));
    vc_voice_start(&v, &w, 100);
    vc_voice_fade(&v, 0);
    CHECK(vc_voice_render(&v, out, 64) == 0);
}

static void test_tracker(void) {
    vc_tracker t;
    memset(&t, 0, sizeof t);
    CHECK(vc_track(&t, 0x1000, 1404, 0, 0) == 1);
    CHECK(t.start == 0);
    CHECK(vc_track(&t, 0x1000, 1404, 0, 5) == 0);
    CHECK(vc_track(&t, 0x1000, 1404, 0, 40) == 0);
    CHECK(vc_track(&t, 0x1000, 1404, 1, 40) == 1);
    CHECK(t.start == 40);
    CHECK(vc_track(&t, 0x1000, 1405, 1, 40) == 1);
    CHECK(vc_track(&t, 0x2000, 1405, 1, 40) == 1);
    CHECK(vc_track(&t, 0x2000, 1405, 1, 0) == 1);  /* the same page shown again: the count dropped */
    CHECK(t.start == 0);
}

int main(int argc, char** argv) {
    if (argc != 4) { printf("usage: test_core vector.wwv vector.pcm voices.idx\n"); return 2; }
    test_decoder_matches_reference(argv[1], argv[2]);
    test_parse_rejects_bad_files();
    test_decoder_masks_invalid_predictor();
    test_index_lookup(argv[3]);
    test_pace();
    test_fade_reaches_silence_monotonically();
    test_gain_clamps();
    test_voice_ends_with_its_samples();
    test_tracker();
    if (failures) { printf("%d check(s) failed\n", failures); return 1; }
    printf("core tests passed\n");
    return 0;
}
