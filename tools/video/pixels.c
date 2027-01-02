/* Fixed 256 by 240 pipe pictures. The Python wrapper checks all buffer
 * lengths. Read the index bytewise, including emphasis, on every host. */
#include <stdint.h>
#include <stddef.h>

enum { PIXELS = 256 * 240 };

static inline const uint8_t *color(const uint8_t *video, const uint8_t *palette, int i) {
    unsigned index = video[2*i] | ((video[2*i+1] & 1u) << 8);
    return palette + 3 * index;
}

void sentar_rgb(const uint8_t *video, const uint8_t *palette, uint8_t *out) {
    for (int i = 0; i < PIXELS; ++i) {
        const uint8_t *p = color(video, palette, i);
        out[3*i] = p[0];
        out[3*i+1] = p[1];
        out[3*i+2] = p[2];
    }
}

static inline int difference(int x, int y) {
    return x < y ? y - x : x - y;
}

/* Count a pixel at most once. A negative result means over budget. */
int sentar_outliers(const uint8_t *video, const uint8_t *palette, const uint8_t *rgb,
                    const uint8_t *mask, int tolerance, int budget) {
    int count = 0;
    for (int i = 0; i < PIXELS; ++i) {
        if (mask && !mask[i]) continue;
        const uint8_t *p = color(video, palette, i);
        if (difference(p[0], rgb[3*i]) > tolerance ||
            difference(p[1], rgb[3*i+1]) > tolerance ||
            difference(p[2], rgb[3*i+2]) > tolerance) {
            if (++count > budget) return -1;
        }
    }
    return count;
}

/* The largest possible sum is 61440 * 3 * 56. Keep a one-bit difference
 * visible even if halving the channels erased every difference. */
int sentar_loss(const uint8_t *video, const uint8_t *palette, const uint8_t *rgb,
                const uint8_t *mask) {
    int loss = 0, changed = 0;
    for (int i = 0; i < PIXELS; ++i) {
        if (mask && !mask[i]) continue;
        const uint8_t *p = color(video, palette, i);
        for (int k = 0; k < 3; ++k) {
            int a = p[k], b = rgb[3*i+k];
            int d = difference(a >> 1, b >> 1);
            changed |= a ^ b;
            loss += d < 56 ? d : 56;
        }
    }
    return loss ? loss : (changed != 0);
}

void sentar_luma(const uint8_t *rgb, uint8_t *out, size_t pixels) {
    for (size_t i = 0; i < pixels; ++i) {
        out[i] = (uint8_t)((77 * rgb[3*i] + 150 * rgb[3*i+1] + 29 * rgb[3*i+2] + 128) >> 8);
    }
}

void sentar_delta(const uint8_t *a, const uint8_t *b, uint8_t *out, size_t bytes) {
    for (size_t i = 0; i < bytes; ++i) out[i] = (uint8_t)difference(a[i], b[i]);
}
