#include "circuit_intrinsics.h"

/* Eight-point radix-2 DIT FFT, natural-order output, negative exponent.
 * Bit-reversed input and three butterfly stages; Q15 twiddle coefficients.
 * Real pixels are centered by 128. Real/imaginary coefficients remain signed.
 */
const int fft8_reverse[8] = {0, 4, 2, 6, 1, 5, 3, 7};
const int fft8_wr[4] = {32768, 23170, 0, -23170};
const int fft8_wi[4] = {0, -23170, -32768, -23170};

void fft8_forward(int input[8], int real[8], int imag[8]) {
    int r[8], q[8];
    for (int i = 0; i < 8; ++i) {
        r[i] = input[fft8_reverse[i]] - 128;
        q[i] = 0;
    }
    for (int stage = 0; stage < 3; ++stage) {
        int span = 2 << stage;
        int half = span / 2;
        int butterfly = 0;
        for (int base = 0; base < 8; base = base + span) {
            for (int j = 0; j < half; ++j) {
                int a = base + j;
                int b = a + half;
                int k = j * (8 / span);
                int tr = circuit_round_shift((long long)r[b] * fft8_wr[k]
                                           - (long long)q[b] * fft8_wi[k], 15);
                int ti = circuit_round_shift((long long)r[b] * fft8_wi[k]
                                           + (long long)q[b] * fft8_wr[k], 15);
                int ur = r[a];
                int ui = q[a];
                int group = 16 * stage + 4 * butterfly;
                r[a] = circuit_add(group, ur, tr);
                q[a] = circuit_add(group + 1, ui, ti);
                r[b] = circuit_sub(group + 2, ur, tr);
                q[b] = circuit_sub(group + 3, ui, ti);
                butterfly = butterfly + 1;
            }
        }
    }
    for (int k = 0; k < 8; ++k) {
        real[k] = r[k];
        imag[k] = q[k];
    }
}

/* Exact floating-point inverse is an evaluation transform, outside the
 * forward-FFT hardware area scope (the same convention as the DCT backend).
 * Tables and the inverse body are below; no runtime trigonometry is needed.
 */
const double fft8_cos[8][8] = {
    {1, 1, 1, 1, 1, 1, 1, 1},
    {1, 0.70710678118654757, 0, -0.70710678118654746, -1, -0.70710678118654768, 0, 0.70710678118654735},
    {1, 0, -1, 0, 1, 0, -1, 0},
    {1, -0.70710678118654746, 0, 0.70710678118654768, -1, 0.70710678118654657, 0, -0.70710678118654735},
    {1, -1, 1, -1, 1, -1, 1, -1},
    {1, -0.70710678118654768, 0, 0.70710678118654657, -1, 0.70710678118654746, 0, -0.70710678118654613},
    {1, 0, -1, 0, 1, 0, -1, 0},
    {1, 0.70710678118654735, 0, -0.70710678118654735, -1, -0.70710678118654613, 0, 0.70710678118655046}
};
const double fft8_sin[8][8] = {
    {0, 0, 0, 0, 0, 0, 0, 0},
    {0, 0.70710678118654746, 1, 0.70710678118654757, 0, -0.70710678118654746, -1, -0.70710678118654768},
    {0, 1, 0, -1, 0, 1, 0, -1},
    {0, 0.70710678118654757, -1, 0.70710678118654735, 0, -0.70710678118654846, 1, -0.70710678118654768},
    {0, 0, 0, 0, 0, 0, 0, 0},
    {0, -0.70710678118654746, 1, -0.70710678118654846, 0, 0.70710678118654757, -1, 0.70710678118654891},
    {0, -1, 0, 1, 0, -1, 0, 1},
    {0, -0.70710678118654768, -1, -0.70710678118654768, 0, 0.70710678118654891, 1, 0.70710678118654458}
};

void fft8_kernel(int input[8], double output[8]) {
    int real[8], imag[8];
    fft8_forward(input, real, imag);
    for (int n = 0; n < 8; ++n) {
        double sum = 0.0;
        for (int k = 0; k < 8; ++k)
            sum = sum + fft8_cos[n][k] * real[k] - fft8_sin[n][k] * imag[k];
        output[n] = circuit_clip(0.125 * sum + 128.0, 0, 255);
    }
}
