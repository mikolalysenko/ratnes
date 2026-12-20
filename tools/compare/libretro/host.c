/* Minimal headless libretro frontend for ratnes RAM trace comparison.
 *
 * No external dependencies beyond libc and dlopen.
 *
 * Usage:
 *   host CORE.dylib ROM.nes PAD OUT.ram [--input-offset D] [--frames N]
 *        [--opt KEY=VAL]... [--sysdir DIR] [--savedir DIR] [--meta OUT.json]
 *        [--wram-out OUT.bin] [--vram-out OUT.bin] [--blargg-reset] [--quiet]
 *
 * Pass "-" for PAD when running with no input movie.
 */

#include <dlfcn.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* ---- Minimal libretro ABI definitions (libretro.h) ---- */

#define RETRO_API_VERSION 1

#define RETRO_DEVICE_MASK       0xff
#define RETRO_DEVICE_NONE       0
#define RETRO_DEVICE_JOYPAD     1

#define RETRO_DEVICE_ID_JOYPAD_B      0
#define RETRO_DEVICE_ID_JOYPAD_Y      1
#define RETRO_DEVICE_ID_JOYPAD_SELECT 2
#define RETRO_DEVICE_ID_JOYPAD_START  3
#define RETRO_DEVICE_ID_JOYPAD_UP     4
#define RETRO_DEVICE_ID_JOYPAD_DOWN   5
#define RETRO_DEVICE_ID_JOYPAD_LEFT   6
#define RETRO_DEVICE_ID_JOYPAD_RIGHT  7
#define RETRO_DEVICE_ID_JOYPAD_A      8
#define RETRO_DEVICE_ID_JOYPAD_MASK   256

#define RETRO_MEMORY_SAVE_RAM   0
#define RETRO_MEMORY_SYSTEM_RAM 2
#define RETRO_MEMORY_VIDEO_RAM  3

#define RETRO_ENVIRONMENT_SET_ROTATION               1
#define RETRO_ENVIRONMENT_GET_OVERSCAN               2
#define RETRO_ENVIRONMENT_GET_CAN_DUPE               3
#define RETRO_ENVIRONMENT_SET_MESSAGE                6
#define RETRO_ENVIRONMENT_SHUTDOWN                   7
#define RETRO_ENVIRONMENT_SET_PERFORMANCE_LEVEL      8
#define RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY       9
#define RETRO_ENVIRONMENT_SET_PIXEL_FORMAT           10
#define RETRO_ENVIRONMENT_SET_INPUT_DESCRIPTORS      11
#define RETRO_ENVIRONMENT_GET_VARIABLE               15
#define RETRO_ENVIRONMENT_SET_VARIABLES              16
#define RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE        17
#define RETRO_ENVIRONMENT_SET_SUPPORT_NO_GAME        18
#define RETRO_ENVIRONMENT_GET_LOG_INTERFACE          27
#define RETRO_ENVIRONMENT_GET_CORE_ASSETS_DIRECTORY  30
#define RETRO_ENVIRONMENT_GET_SAVE_DIRECTORY         31
#define RETRO_ENVIRONMENT_SET_SYSTEM_AV_INFO         32
#define RETRO_ENVIRONMENT_SET_CONTROLLER_INFO        35
#define RETRO_ENVIRONMENT_EXPERIMENTAL 0x10000
#define RETRO_ENVIRONMENT_SET_MEMORY_MAPS            (36 | RETRO_ENVIRONMENT_EXPERIMENTAL)
#define RETRO_ENVIRONMENT_SET_GEOMETRY               37
#define RETRO_ENVIRONMENT_GET_LANGUAGE               39
#define RETRO_ENVIRONMENT_SET_SUPPORT_ACHIEVEMENTS   42
#define RETRO_ENVIRONMENT_SET_SERIALIZATION_QUIRKS   44
#define RETRO_ENVIRONMENT_GET_INPUT_BITMASKS         51
#define RETRO_ENVIRONMENT_GET_CORE_OPTIONS_VERSION   52
#define RETRO_ENVIRONMENT_SET_CORE_OPTIONS           53
#define RETRO_ENVIRONMENT_SET_CORE_OPTIONS_INTL      54
#define RETRO_ENVIRONMENT_SET_CORE_OPTIONS_DISPLAY   55
#define RETRO_ENVIRONMENT_GET_PREFERRED_HW_RENDER    56
#define RETRO_ENVIRONMENT_GET_DISK_CONTROL_INTERFACE_VERSION 57
#define RETRO_ENVIRONMENT_SET_CORE_OPTIONS_V2        67
#define RETRO_ENVIRONMENT_SET_CORE_OPTIONS_V2_INTL   68
#define RETRO_ENVIRONMENT_SET_CORE_OPTIONS_UPDATE_DISPLAY_CALLBACK 69
#define RETRO_ENVIRONMENT_GET_SAVESTATE_CONTEXT      74

#define RETRO_LANGUAGE_ENGLISH 0
#define RETRO_PIXEL_FORMAT_0RGB1555 0
#define RETRO_PIXEL_FORMAT_XRGB8888 1
#define RETRO_PIXEL_FORMAT_RGB565   2

#define RETRO_LOG_DEBUG 0
#define RETRO_LOG_INFO  1
#define RETRO_LOG_WARN  2
#define RETRO_LOG_ERROR 3

struct retro_game_info {
    const char *path;
    const void *data;
    size_t size;
    const char *meta;
};

struct retro_system_info {
    const char *library_name;
    const char *library_version;
    const char *valid_extensions;
    bool need_fullpath;
    bool block_extract;
};

struct retro_game_geometry {
    unsigned base_width;
    unsigned base_height;
    unsigned max_width;
    unsigned max_height;
    float aspect_ratio;
};

struct retro_system_timing {
    double fps;
    double sample_rate;
};

struct retro_system_av_info {
    struct retro_game_geometry geometry;
    struct retro_system_timing timing;
};

struct retro_variable {
    const char *key;
    const char *value;
};

struct retro_core_option_value {
    const char *value;
    const char *label;
};

#define RETRO_NUM_CORE_OPTION_VALUES_MAX 128

struct retro_core_option_definition {
    const char *key;
    const char *desc;
    const char *info;
    struct retro_core_option_value values[RETRO_NUM_CORE_OPTION_VALUES_MAX];
    const char *default_value;
};

struct retro_core_options_intl {
    struct retro_core_option_definition *us;
    struct retro_core_option_definition *local;
};

struct retro_core_option_v2_category {
    const char *key;
    const char *desc;
    const char *info;
};

struct retro_core_option_v2_definition {
    const char *key;
    const char *desc;
    const char *desc_categorized;
    const char *info;
    const char *info_categorized;
    const char *category_key;
    struct retro_core_option_value values[RETRO_NUM_CORE_OPTION_VALUES_MAX];
    const char *default_value;
};

struct retro_core_options_v2 {
    struct retro_core_option_v2_category *categories;
    struct retro_core_option_v2_definition *definitions;
};

struct retro_core_options_v2_intl {
    struct retro_core_options_v2 *us;
    struct retro_core_options_v2 *local;
};

struct retro_memory_descriptor {
    uint64_t flags;
    void *ptr;
    size_t offset;
    size_t start;
    size_t select;
    size_t disconnect;
    size_t len;
    const char *addrspace;
};

struct retro_memory_map {
    const struct retro_memory_descriptor *descriptors;
    unsigned num_descriptors;
};

typedef void (*retro_log_printf_t)(int level, const char *fmt, ...);
struct retro_log_callback {
    retro_log_printf_t log;
};

typedef bool (*retro_environment_t)(unsigned cmd, void *data);
typedef void (*retro_video_refresh_t)(const void *data, unsigned width, unsigned height, size_t pitch);
typedef void (*retro_audio_sample_t)(int16_t left, int16_t right);
typedef size_t (*retro_audio_sample_batch_t)(const int16_t *data, size_t frames);
typedef void (*retro_input_poll_t)(void);
typedef int16_t (*retro_input_state_t)(unsigned port, unsigned device, unsigned index, unsigned id);

/* ---- State ---- */

typedef struct {
    char *key;
    char *value;
    char *default_val;
    bool overridden;
    bool queried;
    char *answered;
} var_entry_t;

typedef struct {
    uint16_t pad[2];
    bool reset;
} pad_frame_t;

static var_entry_t *g_vars = NULL;
static size_t g_vars_len = 0;
static size_t g_vars_cap = 0;

static pad_frame_t *g_pad = NULL;
static size_t g_pad_len = 0;
static uint16_t g_cur_pad[2] = {0, 0};

static const char *g_sysdir = ".";
static const char *g_savedir = ".";
static int g_pixel_format = -1;
static bool g_quiet = false;
static bool g_supports_bitmask = false;
static int g_overscan_queried = 0;
static double g_fps = 0.0;
static double g_sample_rate = 0.0;

static struct retro_memory_descriptor *g_mem_descs = NULL;
static size_t g_mem_descs_len = 0;

static char *xstrdup(const char *s) {
    if (!s) return NULL;
    size_t n = strlen(s) + 1;
    char *p = (char *)malloc(n);
    if (!p) { perror("malloc"); exit(2); }
    memcpy(p, s, n);
    return p;
}

static void clear_mem_descs(void) {
    for (size_t i = 0; i < g_mem_descs_len; i++) {
        free((void *)g_mem_descs[i].addrspace);
    }
    free(g_mem_descs);
    g_mem_descs = NULL;
    g_mem_descs_len = 0;
}

static void save_mem_descs(const struct retro_memory_map *mm) {
    clear_mem_descs();
    if (!mm || !mm->descriptors || mm->num_descriptors == 0) return;
    g_mem_descs = (struct retro_memory_descriptor *)calloc(
        mm->num_descriptors, sizeof(struct retro_memory_descriptor));
    if (!g_mem_descs) { perror("calloc"); exit(2); }
    g_mem_descs_len = mm->num_descriptors;
    for (size_t i = 0; i < g_mem_descs_len; i++) {
        g_mem_descs[i] = mm->descriptors[i];
        g_mem_descs[i].addrspace = mm->descriptors[i].addrspace
            ? xstrdup(mm->descriptors[i].addrspace)
            : NULL;
    }
}

static const struct retro_memory_descriptor *find_cpu_desc(size_t addr) {
    const size_t ppu_bit = (size_t)1 << 31;
    for (size_t i = 0; i < g_mem_descs_len; i++) {
        const struct retro_memory_descriptor *d = &g_mem_descs[i];
        if (!d->ptr || d->len == 0) continue;
        if (d->start & ppu_bit) continue;
        if (d->addrspace && d->addrspace[0] != '\0' && strcmp(d->addrspace, "CPU") != 0) {
            continue;
        }
        if (d->select == 0) {
            if (addr >= d->start && addr < d->start + d->len) return d;
        } else if (((addr ^ d->start) & d->select) == 0) {
            size_t rel = (addr - d->start) & ~d->disconnect;
            if (rel < d->len) return d;
        }
    }
    return NULL;
}

static size_t read_mmap_wram(uint8_t out[8192]) {
    size_t found = 0;
    memset(out, 0, 8192);
    for (size_t off = 0; off < 8192; off++) {
        size_t addr = 0x6000 + off;
        const struct retro_memory_descriptor *d = find_cpu_desc(addr);
        if (!d) continue;
        size_t rel = (d->select == 0) ? (addr - d->start) : ((addr - d->start) & ~d->disconnect);
        if (rel >= d->len) continue;
        out[off] = ((const uint8_t *)d->ptr)[d->offset + rel];
        found++;
    }
    return found;
}

static const struct retro_memory_descriptor *find_nt_desc(void) {
    for (size_t i = 0; i < g_mem_descs_len; i++) {
        const struct retro_memory_descriptor *d = &g_mem_descs[i];
        if (!d->ptr || d->len == 0 || !d->addrspace) continue;
        if (strcmp(d->addrspace, "NTARAM") == 0 || strcmp(d->addrspace, "PPUNTA") == 0) {
            return d;
        }
    }
    return NULL;
}

static var_entry_t *find_or_add_var(const char *key) {
    for (size_t i = 0; i < g_vars_len; i++) {
        if (strcmp(g_vars[i].key, key) == 0) return &g_vars[i];
    }
    if (g_vars_len == g_vars_cap) {
        size_t ncap = g_vars_cap ? g_vars_cap * 2 : 32;
        g_vars = (var_entry_t *)realloc(g_vars, ncap * sizeof(var_entry_t));
        if (!g_vars) { perror("realloc"); exit(2); }
        g_vars_cap = ncap;
    }
    var_entry_t *e = &g_vars[g_vars_len++];
    memset(e, 0, sizeof(*e));
    e->key = xstrdup(key);
    return e;
}

static void record_default_var(const char *key, const char *defval) {
    if (!key) return;
    var_entry_t *e = find_or_add_var(key);
    free(e->default_val);
    e->default_val = defval ? xstrdup(defval) : NULL;
}

static void set_override_var(const char *key, const char *val) {
    var_entry_t *e = find_or_add_var(key);
    free(e->value);
    e->value = xstrdup(val);
    e->overridden = true;
}

static void parse_legacy_variables(const struct retro_variable *vars) {
    if (!vars) return;
    for (; vars->key && vars->value; vars++) {
        const char *semi = strstr(vars->value, "; ");
        const char *start = semi ? semi + 2 : vars->value;
        const char *pipe = strchr(start, '|');
        size_t len = pipe ? (size_t)(pipe - start) : strlen(start);
        char *def = (char *)malloc(len + 1);
        if (!def) { perror("malloc"); exit(2); }
        memcpy(def, start, len);
        def[len] = '\0';
        record_default_var(vars->key, def);
        free(def);
    }
}

static void parse_options_v1(const struct retro_core_option_definition *defs) {
    if (!defs) return;
    for (; defs->key; defs++) {
        const char *def = defs->default_value ? defs->default_value : defs->values[0].value;
        record_default_var(defs->key, def);
    }
}

static void parse_options_v2(const struct retro_core_options_v2 *opts) {
    if (!opts || !opts->definitions) return;
    const struct retro_core_option_v2_definition *d = opts->definitions;
    for (; d->key; d++) {
        const char *def = d->default_value ? d->default_value : d->values[0].value;
        record_default_var(d->key, def);
    }
}

static void core_log(int level, const char *fmt, ...) {
    if (g_quiet && level < RETRO_LOG_WARN) return;
    if (level < RETRO_LOG_WARN) return;
    const char *tag = (level == RETRO_LOG_ERROR) ? "ERROR" : "WARN";
    fprintf(stderr, "[core %s] ", tag);
    va_list ap;
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    va_end(ap);
}

static bool env_cb(unsigned cmd, void *data) {
    switch (cmd) {
    case RETRO_ENVIRONMENT_SET_PIXEL_FORMAT: {
        int fmt = *(const int *)data;
        if (fmt == RETRO_PIXEL_FORMAT_XRGB8888 ||
            fmt == RETRO_PIXEL_FORMAT_RGB565 ||
            fmt == RETRO_PIXEL_FORMAT_0RGB1555) {
            g_pixel_format = fmt;
            if (!g_quiet) fprintf(stderr, "[env] SET_PIXEL_FORMAT = %d\n", fmt);
            return true;
        }
        return false;
    }
    case RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY:
        *(const char **)data = g_sysdir;
        if (!g_quiet) fprintf(stderr, "[env] GET_SYSTEM_DIRECTORY -> %s\n", g_sysdir);
        return true;
    case RETRO_ENVIRONMENT_GET_SAVE_DIRECTORY:
        *(const char **)data = g_savedir;
        if (!g_quiet) fprintf(stderr, "[env] GET_SAVE_DIRECTORY -> %s\n", g_savedir);
        return true;
    case RETRO_ENVIRONMENT_GET_CORE_ASSETS_DIRECTORY:
        *(const char **)data = g_sysdir;
        return true;
    case RETRO_ENVIRONMENT_GET_CAN_DUPE:
        *(bool *)data = true;
        return true;
    case RETRO_ENVIRONMENT_GET_OVERSCAN:
        *(bool *)data = false;
        g_overscan_queried = 1;
        if (!g_quiet) fprintf(stderr, "[env] GET_OVERSCAN -> false\n");
        return true;
    case RETRO_ENVIRONMENT_GET_LOG_INTERFACE: {
        struct retro_log_callback *cb = (struct retro_log_callback *)data;
        cb->log = core_log;
        return true;
    }
    case RETRO_ENVIRONMENT_GET_LANGUAGE:
        *(unsigned *)data = RETRO_LANGUAGE_ENGLISH;
        return true;
    case RETRO_ENVIRONMENT_GET_INPUT_BITMASKS:
        g_supports_bitmask = true;
        return true;
    case RETRO_ENVIRONMENT_GET_CORE_OPTIONS_VERSION:
        *(unsigned *)data = 2;
        return true;
    case RETRO_ENVIRONMENT_SET_VARIABLES:
        parse_legacy_variables((const struct retro_variable *)data);
        return true;
    case RETRO_ENVIRONMENT_SET_CORE_OPTIONS:
        parse_options_v1((const struct retro_core_option_definition *)data);
        return true;
    case RETRO_ENVIRONMENT_SET_CORE_OPTIONS_INTL: {
        const struct retro_core_options_intl *intl = (const struct retro_core_options_intl *)data;
        if (intl) parse_options_v1(intl->us);
        return true;
    }
    case RETRO_ENVIRONMENT_SET_CORE_OPTIONS_V2:
        parse_options_v2((const struct retro_core_options_v2 *)data);
        return true;
    case RETRO_ENVIRONMENT_SET_CORE_OPTIONS_V2_INTL: {
        const struct retro_core_options_v2_intl *intl = (const struct retro_core_options_v2_intl *)data;
        if (intl) parse_options_v2(intl->us);
        return true;
    }
    case RETRO_ENVIRONMENT_GET_VARIABLE: {
        struct retro_variable *var = (struct retro_variable *)data;
        if (!var || !var->key) return false;
        var_entry_t *e = find_or_add_var(var->key);
        const char *ans = e->overridden ? e->value : e->default_val;
        var->value = ans;
        e->queried = true;
        free(e->answered);
        e->answered = ans ? xstrdup(ans) : NULL;
        if (!g_quiet) {
            fprintf(stderr, "[var] %s -> %s%s\n", var->key,
                    ans ? ans : "(null)", e->overridden ? " [override]" : " [default]");
        }
        return ans != NULL;
    }
    case RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE:
        *(bool *)data = false;
        return true;
    case RETRO_ENVIRONMENT_SET_MEMORY_MAPS:
        save_mem_descs((const struct retro_memory_map *)data);
        return true;
    case RETRO_ENVIRONMENT_SET_PERFORMANCE_LEVEL:
    case RETRO_ENVIRONMENT_SET_INPUT_DESCRIPTORS:
    case RETRO_ENVIRONMENT_SET_CONTROLLER_INFO:
    case RETRO_ENVIRONMENT_SET_SUPPORT_NO_GAME:
    case RETRO_ENVIRONMENT_SET_SUPPORT_ACHIEVEMENTS:
    case RETRO_ENVIRONMENT_SET_SERIALIZATION_QUIRKS:
    case RETRO_ENVIRONMENT_SET_CORE_OPTIONS_DISPLAY:
    case RETRO_ENVIRONMENT_SET_CORE_OPTIONS_UPDATE_DISPLAY_CALLBACK:
    case RETRO_ENVIRONMENT_SET_GEOMETRY:
    case RETRO_ENVIRONMENT_SET_ROTATION:
    case RETRO_ENVIRONMENT_SET_MESSAGE:
        return true;
    case RETRO_ENVIRONMENT_SET_SYSTEM_AV_INFO: {
        const struct retro_system_av_info *av = (const struct retro_system_av_info *)data;
        if (av) {
            g_fps = av->timing.fps;
            g_sample_rate = av->timing.sample_rate;
        }
        return true;
    }
    case RETRO_ENVIRONMENT_SHUTDOWN:
        return true;
    default:
        return false;
    }
}

static void video_cb(const void *data, unsigned width, unsigned height, size_t pitch) {
    (void)data; (void)width; (void)height; (void)pitch;
}

static void audio_sample_cb(int16_t left, int16_t right) {
    (void)left; (void)right;
}

static size_t audio_batch_cb(const int16_t *data, size_t frames) {
    (void)data;
    return frames;
}

static void input_poll_cb(void) {}

static int16_t input_state_cb(unsigned port, unsigned device, unsigned index, unsigned id) {
    if (port > 1 || index != 0) return 0;
    if ((device & RETRO_DEVICE_MASK) != RETRO_DEVICE_JOYPAD) return 0;
    if (id == RETRO_DEVICE_ID_JOYPAD_MASK) return (int16_t)g_cur_pad[port];
    if (id >= 16) return 0;
    return (g_cur_pad[port] & (1u << id)) ? 1 : 0;
}

/* Pad order: RLDUTSBA */
static uint16_t parse_pad_str(const char *s) {
    static const int ids[8] = {
        RETRO_DEVICE_ID_JOYPAD_RIGHT,
        RETRO_DEVICE_ID_JOYPAD_LEFT,
        RETRO_DEVICE_ID_JOYPAD_DOWN,
        RETRO_DEVICE_ID_JOYPAD_UP,
        RETRO_DEVICE_ID_JOYPAD_START,
        RETRO_DEVICE_ID_JOYPAD_SELECT,
        RETRO_DEVICE_ID_JOYPAD_B,
        RETRO_DEVICE_ID_JOYPAD_A,
    };
    uint16_t mask = 0;
    for (int i = 0; i < 8 && s[i] && s[i] != '|' && s[i] != ' '; i++) {
        if (s[i] != '.' && s[i] != '\r' && s[i] != '\n') {
            mask |= (uint16_t)(1u << ids[i]);
        }
    }
    return mask;
}

static void load_pad_file(const char *path) {
    if (!path || strcmp(path, "-") == 0) return;
    FILE *fp = fopen(path, "rb");
    if (!fp) {
        fprintf(stderr, "error: cannot open pad file %s\n", path);
        exit(1);
    }
    size_t cap = 1024;
    g_pad = (pad_frame_t *)malloc(cap * sizeof(pad_frame_t));
    if (!g_pad) { perror("malloc"); exit(2); }
    char line[256];
    while (fgets(line, sizeof(line), fp)) {
        size_t len = strlen(line);
        while (len > 0 && (line[len - 1] == '\n' || line[len - 1] == '\r')) {
            line[--len] = '\0';
        }
        if (len == 0 || line[0] == '#') continue;
        if (g_pad_len == cap) {
            cap *= 2;
            g_pad = (pad_frame_t *)realloc(g_pad, cap * sizeof(pad_frame_t));
            if (!g_pad) { perror("realloc"); exit(2); }
        }
        pad_frame_t pf;
        pf.pad[0] = parse_pad_str(line);
        pf.pad[1] = 0;
        pf.reset = false;
        const char *pipe = strchr(line, '|');
        if (pipe) pf.pad[1] = parse_pad_str(pipe + 1);
        if (len >= 6 && strcmp(line + len - 6, " reset") == 0) pf.reset = true;
        g_pad[g_pad_len++] = pf;
    }
    fclose(fp);
}

static uint8_t *read_entire_file(const char *path, size_t *out_size) {
    FILE *fp = fopen(path, "rb");
    if (!fp) {
        fprintf(stderr, "error: cannot open %s\n", path);
        exit(1);
    }
    fseek(fp, 0, SEEK_END);
    long sz = ftell(fp);
    fseek(fp, 0, SEEK_SET);
    if (sz <= 0) {
        fprintf(stderr, "error: empty or unreadable file %s\n", path);
        fclose(fp);
        exit(1);
    }
    uint8_t *buf = (uint8_t *)malloc((size_t)sz);
    if (!buf) { perror("malloc"); fclose(fp); exit(2); }
    if (fread(buf, 1, (size_t)sz, fp) != (size_t)sz) {
        fprintf(stderr, "error: short read on %s\n", path);
        free(buf);
        fclose(fp);
        exit(1);
    }
    fclose(fp);
    *out_size = (size_t)sz;
    return buf;
}

static void write_json_str(FILE *fp, const char *s) {
    if (!s) { fputs("null", fp); return; }
    fputc('"', fp);
    for (const char *p = s; *p; p++) {
        unsigned char c = (unsigned char)*p;
        if (c == '"' || c == '\\') { fputc('\\', fp); fputc(c, fp); }
        else if (c == '\n') fputs("\\n", fp);
        else if (c == '\r') fputs("\\r", fp);
        else if (c == '\t') fputs("\\t", fp);
        else if (c < 0x20) fprintf(fp, "\\u%04x", c);
        else fputc(c, fp);
    }
    fputc('"', fp);
}

static void write_meta_json(const char *path, const struct retro_system_info *sys,
                            const uint8_t init_ram[16], size_t frames, int input_offset,
                            size_t ram_size, size_t save_ram_size, size_t video_ram_size,
                            size_t mmap_wram_size, size_t mmap_nt_size,
                            const char *wram_source, const char *vram_source,
                            const char *mmap_nt_space) {
    FILE *fp = fopen(path, "wb");
    if (!fp) {
        fprintf(stderr, "error: cannot open meta output %s\n", path);
        exit(1);
    }
    fputs("{\n  \"library_name\": ", fp);
    write_json_str(fp, sys->library_name);
    fputs(",\n  \"library_version\": ", fp);
    write_json_str(fp, sys->library_version);
    fprintf(fp, ",\n  \"need_fullpath\": %s", sys->need_fullpath ? "true" : "false");
    fprintf(fp, ",\n  \"fps\": %.6f", g_fps);
    fprintf(fp, ",\n  \"sample_rate\": %.2f", g_sample_rate);
    fprintf(fp, ",\n  \"pixel_format\": %d", g_pixel_format);
    fprintf(fp, ",\n  \"supports_bitmask\": %s", g_supports_bitmask ? "true" : "false");
    fprintf(fp, ",\n  \"overscan_queried\": %s", g_overscan_queried ? "true" : "false");
    fprintf(fp, ",\n  \"system_ram_size\": %zu", ram_size);
    fprintf(fp, ",\n  \"save_ram_size\": %zu", save_ram_size);
    fprintf(fp, ",\n  \"video_ram_size\": %zu", video_ram_size);
    fprintf(fp, ",\n  \"mmap_wram_size\": %zu", mmap_wram_size);
    fprintf(fp, ",\n  \"mmap_nt_size\": %zu", mmap_nt_size);
    fputs(",\n  \"wram_source\": ", fp);
    write_json_str(fp, wram_source);
    fputs(",\n  \"vram_source\": ", fp);
    write_json_str(fp, vram_source);
    fputs(",\n  \"mmap_nt_space\": ", fp);
    write_json_str(fp, mmap_nt_space);
    fprintf(fp, ",\n  \"frames\": %zu", frames);
    fprintf(fp, ",\n  \"input_offset\": %d", input_offset);
    fputs(",\n  \"power_on_ram_first16\": \"", fp);
    for (int i = 0; i < 16; i++) {
        if (i) fputc(' ', fp);
        fprintf(fp, "%02X", init_ram[i]);
    }
    fputs("\",\n  \"variables_queried\": {\n", fp);
    bool first = true;
    for (size_t i = 0; i < g_vars_len; i++) {
        if (!g_vars[i].queried) continue;
        if (!first) fputs(",\n", fp);
        first = false;
        fputs("    ", fp);
        write_json_str(fp, g_vars[i].key);
        fputs(": ", fp);
        write_json_str(fp, g_vars[i].answered);
    }
    fputs("\n  },\n  \"variables_available\": {\n", fp);
    first = true;
    for (size_t i = 0; i < g_vars_len; i++) {
        if (!first) fputs(",\n", fp);
        first = false;
        fputs("    ", fp);
        write_json_str(fp, g_vars[i].key);
        fputs(": ", fp);
        write_json_str(fp, g_vars[i].default_val);
    }
    fputs("\n  }\n}\n", fp);
    fclose(fp);
}

static void *load_sym(void *lib, const char *name) {
    void *p = dlsym(lib, name);
    if (!p) {
        fprintf(stderr, "error: missing symbol %s: %s\n", name, dlerror());
        exit(1);
    }
    return p;
}

static void usage(void) {
    fprintf(stderr,
        "usage: host CORE.dylib ROM.nes PAD OUT.ram [--input-offset D] [--frames N]\n"
        "            [--opt KEY=VAL]... [--sysdir DIR] [--savedir DIR]\n"
        "            [--meta OUT.json] [--wram-out OUT.bin] [--vram-out OUT.bin]\n"
        "            [--blargg-reset] [--quiet]\n");
}

int main(int argc, char **argv) {
    if (argc < 5) {
        usage();
        return 2;
    }
    const char *core_path = argv[1];
    const char *rom_path = argv[2];
    const char *pad_path = argv[3];
    const char *out_path = argv[4];
    int input_offset = 0;
    long req_frames = -1;
    const char *meta_path = NULL;
    const char *wram_out_path = NULL;
    const char *vram_out_path = NULL;
    bool blargg_reset = false;

    for (int i = 5; i < argc; i++) {
        if (strcmp(argv[i], "--input-offset") == 0 && i + 1 < argc) {
            input_offset = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--frames") == 0 && i + 1 < argc) {
            req_frames = atol(argv[++i]);
        } else if (strcmp(argv[i], "--sysdir") == 0 && i + 1 < argc) {
            g_sysdir = argv[++i];
        } else if (strcmp(argv[i], "--savedir") == 0 && i + 1 < argc) {
            g_savedir = argv[++i];
        } else if (strcmp(argv[i], "--meta") == 0 && i + 1 < argc) {
            meta_path = argv[++i];
        } else if (strcmp(argv[i], "--wram-out") == 0 && i + 1 < argc) {
            wram_out_path = argv[++i];
        } else if (strcmp(argv[i], "--vram-out") == 0 && i + 1 < argc) {
            vram_out_path = argv[++i];
        } else if (strcmp(argv[i], "--blargg-reset") == 0) {
            blargg_reset = true;
        } else if (strcmp(argv[i], "--opt") == 0 && i + 1 < argc) {
            char *kv = xstrdup(argv[++i]);
            char *eq = strchr(kv, '=');
            if (!eq) {
                fprintf(stderr, "error: --opt expects KEY=VAL, got %s\n", kv);
                return 2;
            }
            *eq = '\0';
            set_override_var(kv, eq + 1);
            free(kv);
        } else if (strcmp(argv[i], "--quiet") == 0) {
            g_quiet = true;
        } else {
            fprintf(stderr, "error: unknown argument: %s\n", argv[i]);
            usage();
            return 2;
        }
    }

    load_pad_file(pad_path);
    size_t frames = (req_frames > 0) ? (size_t)req_frames : (g_pad_len > 0 ? g_pad_len : 120);

    void *lib = dlopen(core_path, RTLD_LAZY);
    if (!lib) {
        fprintf(stderr, "error: dlopen(%s) failed: %s\n", core_path, dlerror());
        return 1;
    }

    void (*p_set_env)(retro_environment_t) = load_sym(lib, "retro_set_environment");
    void (*p_set_video)(retro_video_refresh_t) = load_sym(lib, "retro_set_video_refresh");
    void (*p_set_audio)(retro_audio_sample_t) = load_sym(lib, "retro_set_audio_sample");
    void (*p_set_audio_batch)(retro_audio_sample_batch_t) = load_sym(lib, "retro_set_audio_sample_batch");
    void (*p_set_input_poll)(retro_input_poll_t) = load_sym(lib, "retro_set_input_poll");
    void (*p_set_input_state)(retro_input_state_t) = load_sym(lib, "retro_set_input_state");
    void (*p_set_ctrl_port)(unsigned, unsigned) = load_sym(lib, "retro_set_controller_port_device");
    void (*p_get_sys_info)(struct retro_system_info *) = load_sym(lib, "retro_get_system_info");
    void (*p_get_av_info)(struct retro_system_av_info *) = load_sym(lib, "retro_get_system_av_info");
    unsigned (*p_api_version)(void) = load_sym(lib, "retro_api_version");
    void (*p_init)(void) = load_sym(lib, "retro_init");
    void (*p_deinit)(void) = load_sym(lib, "retro_deinit");
    bool (*p_load_game)(const struct retro_game_info *) = load_sym(lib, "retro_load_game");
    void (*p_unload_game)(void) = load_sym(lib, "retro_unload_game");
    void (*p_reset)(void) = load_sym(lib, "retro_reset");
    void (*p_run)(void) = load_sym(lib, "retro_run");
    void *(*p_mem_data)(unsigned) = load_sym(lib, "retro_get_memory_data");
    size_t (*p_mem_size)(unsigned) = load_sym(lib, "retro_get_memory_size");

    if (p_api_version() != RETRO_API_VERSION) {
        fprintf(stderr, "error: unsupported libretro API version %u\n", p_api_version());
        return 1;
    }

    struct retro_system_info sys_info;
    memset(&sys_info, 0, sizeof(sys_info));
    p_get_sys_info(&sys_info);
    if (!g_quiet) {
        fprintf(stderr, "[core] %s %s (need_fullpath=%d)\n",
                sys_info.library_name ? sys_info.library_name : "?",
                sys_info.library_version ? sys_info.library_version : "?",
                sys_info.need_fullpath ? 1 : 0);
    }

    p_set_env(env_cb);
    p_init();
    p_set_video(video_cb);
    p_set_audio(audio_sample_cb);
    p_set_audio_batch(audio_batch_cb);
    p_set_input_poll(input_poll_cb);
    p_set_input_state(input_state_cb);

    size_t rom_size = 0;
    uint8_t *rom_data = NULL;
    struct retro_game_info gi;
    memset(&gi, 0, sizeof(gi));
    gi.path = rom_path;
    if (!sys_info.need_fullpath) {
        rom_data = read_entire_file(rom_path, &rom_size);
        gi.data = rom_data;
        gi.size = rom_size;
    }

    if (!p_load_game(&gi)) {
        fprintf(stderr, "error: retro_load_game failed for %s\n", rom_path);
        free(rom_data);
        p_deinit();
        return 1;
    }
    free(rom_data);

    p_set_ctrl_port(0, RETRO_DEVICE_JOYPAD);
    p_set_ctrl_port(1, RETRO_DEVICE_JOYPAD);

    struct retro_system_av_info av_info;
    memset(&av_info, 0, sizeof(av_info));
    p_get_av_info(&av_info);
    g_fps = av_info.timing.fps;
    g_sample_rate = av_info.timing.sample_rate;

    const uint8_t *ram = (const uint8_t *)p_mem_data(RETRO_MEMORY_SYSTEM_RAM);
    size_t ram_size = p_mem_size(RETRO_MEMORY_SYSTEM_RAM);
    if (!ram || ram_size < 2048) {
        fprintf(stderr, "error: SYSTEM_RAM unavailable or too small (ptr=%p, size=%zu)\n",
                (const void *)ram, ram_size);
        p_unload_game();
        p_deinit();
        return 1;
    }

    uint8_t init_ram[16];
    memcpy(init_ram, ram, 16);

    FILE *out = fopen(out_path, "wb");
    if (!out) {
        fprintf(stderr, "error: cannot open output %s\n", out_path);
        p_unload_game();
        p_deinit();
        return 1;
    }

    /* Blargg $6000 = $81 reset-request state: 0=idle, 1=waiting, 2=cooldown */
    int reset_state = 0;
    int reset_wait = 0;

    for (size_t f = 0; f < frames; f++) {
        long pad_idx = (long)f - (long)input_offset;
        if (pad_idx >= 0 && (size_t)pad_idx < g_pad_len) {
            g_cur_pad[0] = g_pad[pad_idx].pad[0];
            g_cur_pad[1] = g_pad[pad_idx].pad[1];
            if (g_pad[pad_idx].reset) {
                p_reset();
            }
        } else {
            g_cur_pad[0] = 0;
            g_cur_pad[1] = 0;
        }
        p_run();
        if (blargg_reset) {
            uint8_t bbuf[8192];
            const uint8_t *bp = NULL;
            if (read_mmap_wram(bbuf) == 0x2000) {
                bp = bbuf;
            } else {
                const uint8_t *sr = (const uint8_t *)p_mem_data(RETRO_MEMORY_SAVE_RAM);
                if (sr && p_mem_size(RETRO_MEMORY_SAVE_RAM) >= 4) bp = sr;
            }
            bool sig = bp && bp[1] == 0xDE && bp[2] == 0xB0 && bp[3] == 0x61;
            uint8_t st = sig ? bp[0] : 0xFF;
            if (reset_state == 0 && sig && st == 0x81) {
                reset_state = 1;
                reset_wait = 7; /* >100 ms at 60 Hz, matching blargg's protocol */
            } else if (reset_state == 1) {
                if (reset_wait <= 0) {
                    p_reset();
                    reset_state = 2;
                } else {
                    reset_wait--;
                }
            } else if (reset_state == 2 && (!sig || st != 0x81)) {
                reset_state = 0;
            }
        }
        /* Re-query in case a core reallocates or banks RAM pointers (unlikely for NES). */
        ram = (const uint8_t *)p_mem_data(RETRO_MEMORY_SYSTEM_RAM);
        if (fwrite(ram, 1, 2048, out) != 2048) {
            fprintf(stderr, "error: short write to %s at frame %zu\n", out_path, f);
            fclose(out);
            p_unload_game();
            p_deinit();
            return 1;
        }
    }
    fclose(out);

    const uint8_t *save_ram = (const uint8_t *)p_mem_data(RETRO_MEMORY_SAVE_RAM);
    size_t save_ram_size = p_mem_size(RETRO_MEMORY_SAVE_RAM);
    const uint8_t *video_ram = (const uint8_t *)p_mem_data(RETRO_MEMORY_VIDEO_RAM);
    size_t video_ram_size = p_mem_size(RETRO_MEMORY_VIDEO_RAM);

    uint8_t wram_buf[8192];
    size_t mmap_wram_size = read_mmap_wram(wram_buf);
    const char *wram_source = "none";
    const uint8_t *wram_to_write = NULL;
    size_t wram_write_len = 0;
    if (mmap_wram_size == 0x2000) {
        wram_source = "memory_map";
        wram_to_write = wram_buf;
        wram_write_len = 0x2000;
    } else if (save_ram && save_ram_size >= 0x2000) {
        wram_source = "save_ram";
        wram_to_write = save_ram;
        wram_write_len = 0x2000;
    }

    const struct retro_memory_descriptor *nt_desc = find_nt_desc();
    size_t mmap_nt_size = nt_desc ? nt_desc->len : 0;
    const char *mmap_nt_space = (nt_desc && nt_desc->addrspace) ? nt_desc->addrspace : NULL;
    const char *vram_source = "none";
    const uint8_t *vram_to_write = NULL;
    size_t vram_write_len = 0;
    if (video_ram && video_ram_size >= 2048) {
        vram_source = "video_ram";
        vram_to_write = video_ram;
        vram_write_len = 2048;
    } else if (nt_desc && nt_desc->ptr && nt_desc->len >= 2048) {
        vram_source = "memory_map";
        vram_to_write = ((const uint8_t *)nt_desc->ptr) + nt_desc->offset;
        vram_write_len = 2048;
    }

    if (wram_out_path && wram_to_write && wram_write_len > 0) {
        FILE *wfp = fopen(wram_out_path, "wb");
        if (!wfp) {
            fprintf(stderr, "error: cannot open wram output %s\n", wram_out_path);
            p_unload_game();
            p_deinit();
            return 1;
        }
        if (fwrite(wram_to_write, 1, wram_write_len, wfp) != wram_write_len) {
            fprintf(stderr, "error: short write to %s\n", wram_out_path);
            fclose(wfp);
            p_unload_game();
            p_deinit();
            return 1;
        }
        fclose(wfp);
    }

    if (vram_out_path && vram_to_write && vram_write_len > 0) {
        FILE *vfp = fopen(vram_out_path, "wb");
        if (!vfp) {
            fprintf(stderr, "error: cannot open vram output %s\n", vram_out_path);
            p_unload_game();
            p_deinit();
            return 1;
        }
        if (fwrite(vram_to_write, 1, vram_write_len, vfp) != vram_write_len) {
            fprintf(stderr, "error: short write to %s\n", vram_out_path);
            fclose(vfp);
            p_unload_game();
            p_deinit();
            return 1;
        }
        fclose(vfp);
    }

    if (meta_path) {
        write_meta_json(meta_path, &sys_info, init_ram, frames, input_offset, ram_size,
                        save_ram_size, video_ram_size, mmap_wram_size, mmap_nt_size,
                        wram_source, vram_source, mmap_nt_space);
    }

    clear_mem_descs();
    p_unload_game();
    p_deinit();
    dlclose(lib);
    return 0;
}
