/* Software counterpart of the external signed12 -> signed13 5TE RTL IP.
 * This file is used for native reference checks, never as an HLS input.
 * The circuit implementation stays in third_party/evoapproxlib.
 */
#include <stdint.h>

extern uint64_t add12se_5TE(uint64_t b, uint64_t a);

static int signed5te(unsigned int a, unsigned int b)
{
    uint64_t raw = add12se_5TE((uint64_t)b & 0xfff,
                              (uint64_t)a & 0xfff) & 0x1fff;
    return (raw & 0x1000) ? (int)raw - 0x2000 : (int)raw;
}

int ahti_add5te_0(unsigned int a, unsigned int b) { return signed5te(a, b); }
int ahti_add5te_1(unsigned int a, unsigned int b) { return signed5te(a, b); }
int ahti_add5te_2(unsigned int a, unsigned int b) { return signed5te(a, b); }
