/* Typed HLS port of kernels/fir7.c; independently checked by run.py.
 * Seven byte samples form one preassembled horizontal window.  The exact
 * and 5TE configurations use the same coefficients and final quantization.
 * This prototype contains no ROI controller or bit-flip instrumentation.
 */
#ifndef AHTI_APPROX_5TE
#define AHTI_APPROX_5TE 0
#endif
#ifndef AHTI_FIR7_PIXEL_RANGE
#define AHTI_FIR7_PIXEL_RANGE 1
#endif

/* This call-site specialization is valid ONLY for the unsigned-byte operands
 * below. run.py exhaustively checks all 256*256 input pairs against the raw
 * 5TE C model before HLS. Its signed result is in [8,502], so this mask is an
 * identity while exposing a nonnegative 9-bit range to the HLS front-end.
 * The external signed12 -> signed13 IP and its 32-bit C ABI stay unchanged.
 */
#if AHTI_APPROX_5TE && AHTI_FIR7_PIXEL_RANGE
#define FIR7_PAIR_RESULT(value) ((value) & 511)
#else
#define FIR7_PAIR_RESULT(value) (value)
#endif

#if AHTI_APPROX_5TE
extern int ahti_add5te_0(unsigned int a, unsigned int b);
extern int ahti_add5te_1(unsigned int a, unsigned int b);
extern int ahti_add5te_2(unsigned int a, unsigned int b);
#define FIR7_TOP fir7_5te
#else
static int ahti_add5te_0(unsigned int a, unsigned int b) { return a + b; }
static int ahti_add5te_1(unsigned int a, unsigned int b) { return a + b; }
static int ahti_add5te_2(unsigned int a, unsigned int b) { return a + b; }
#define FIR7_TOP fir7_exact
#endif

unsigned char FIR7_TOP(unsigned char p0, unsigned char p1,
                       unsigned char p2, unsigned char p3,
                       unsigned char p4, unsigned char p5,
                       unsigned char p6)
{
    int outer = FIR7_PAIR_RESULT(ahti_add5te_0(p0, p6));
    int middle = FIR7_PAIR_RESULT(ahti_add5te_1(p1, p5));
    int inner = FIR7_PAIR_RESULT(ahti_add5te_2(p2, p4));
    int sum = outer + 6 * middle + 15 * inner + 20 * p3;
    int value = sum >= 0 ? (sum + 32) >> 6 : -((-sum + 32) >> 6);
    return value < 0 ? 0 : value > 255 ? 255 : (unsigned char)value;
}
