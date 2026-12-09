/* Typed HLS port of kernels/fir7.c; independently checked by run.py.
 * Seven byte samples form one preassembled horizontal window.  The exact
 * and 5TE configurations use the same coefficients and final quantization.
 * This prototype contains no ROI controller or bit-flip instrumentation.
 */
#ifndef AHTI_APPROX_5TE
#define AHTI_APPROX_5TE 0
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
    int outer = ahti_add5te_0(p0, p6);
    int middle = ahti_add5te_1(p1, p5);
    int inner = ahti_add5te_2(p2, p4);
    int sum = outer + 6 * middle + 15 * inner + 20 * p3;
    int value = sum >= 0 ? (sum + 32) >> 6 : -((-sum + 32) >> 6);
    return value < 0 ? 0 : value > 255 ? 255 : (unsigned char)value;
}
