/* Typed HLS port of kernels/fir7.c; independently checked by run.py.
 * Seven byte samples form one preassembled horizontal window.  The exact
 * and external-IP configurations share coefficients and final quantization.
 * This prototype contains no ROI controller or bit-flip instrumentation.
 */
#ifndef AHTI_APPROX_5TE
#define AHTI_APPROX_5TE 0
#endif
#ifndef AHTI_FIR7_PIXEL_RANGE
#define AHTI_FIR7_PIXEL_RANGE 1
#endif
#ifndef AHTI_EXTERNAL_PAIR_ADDERS
#define AHTI_EXTERNAL_PAIR_ADDERS AHTI_APPROX_5TE
#endif
#ifndef AHTI_PAIR_ADDER_0
#define AHTI_PAIR_ADDER_0 ahti_add5te_0
#define AHTI_PAIR_ADDER_1 ahti_add5te_1
#define AHTI_PAIR_ADDER_2 ahti_add5te_2
#endif

/* This specialization is valid ONLY for the unsigned-byte operands below.
 * Each runner exhaustively audits all 256*256 input pairs before HLS and
 * rejects results outside [0,511]. The mask is therefore an identity and
 * exposes the verified range to HLS. run.py retains the original signed12
 * 5TE cell (byte-domain result [8,502]); run_add8u.py binds unsigned8 cells.
 * Both keep the same 32-bit C ABI; neither truncates input data to fit an IP.
 */
#if AHTI_EXTERNAL_PAIR_ADDERS && AHTI_FIR7_PIXEL_RANGE
#define FIR7_PAIR_RESULT(value) ((value) & 511)
#else
#define FIR7_PAIR_RESULT(value) (value)
#endif

#if AHTI_EXTERNAL_PAIR_ADDERS
extern int AHTI_PAIR_ADDER_0(unsigned int a, unsigned int b);
extern int AHTI_PAIR_ADDER_1(unsigned int a, unsigned int b);
extern int AHTI_PAIR_ADDER_2(unsigned int a, unsigned int b);
#ifndef FIR7_TOP
#define FIR7_TOP fir7_5te
#endif
#else
static int AHTI_PAIR_ADDER_0(unsigned int a, unsigned int b) { return a + b; }
static int AHTI_PAIR_ADDER_1(unsigned int a, unsigned int b) { return a + b; }
static int AHTI_PAIR_ADDER_2(unsigned int a, unsigned int b) { return a + b; }
#ifndef FIR7_TOP
#define FIR7_TOP fir7_exact
#endif
#endif

unsigned char FIR7_TOP(unsigned char p0, unsigned char p1,
                       unsigned char p2, unsigned char p3,
                       unsigned char p4, unsigned char p5,
                       unsigned char p6)
{
    int outer = FIR7_PAIR_RESULT(AHTI_PAIR_ADDER_0(p0, p6));
    int middle = FIR7_PAIR_RESULT(AHTI_PAIR_ADDER_1(p1, p5));
    int inner = FIR7_PAIR_RESULT(AHTI_PAIR_ADDER_2(p2, p4));
    int sum = outer + 6 * middle + 15 * inner + 20 * p3;
    int value = sum >= 0 ? (sum + 32) >> 6 : -((-sum + 32) >> 6);
    return value < 0 ? 0 : value > 255 ? 255 : (unsigned char)value;
}
