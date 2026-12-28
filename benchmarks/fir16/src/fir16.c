#include "circuit_intrinsics.h"

/* Direct 16-tap horizontal FIR: 16 products and 15 add nodes before synthesis.
 * Coefficients sum to 64. No symmetric pre-add folding is applied in this C
 * graph. The first eight adder operands fit signed12, including audited error;
 * upper reduction levels stay exact. Window offsets are [-7,+8].
 */
void fir16_kernel(int input[16], double output[1]) {
    const int coefficients[16] = {1,1,2,3,4,6,7,8,8,7,6,4,3,2,1,1};
    int products[16];
    for (int i = 0; i < 16; ++i)
        products[i] = input[i] * coefficients[i];
    int group = 0;
    for (int count = 8; count > 0; count = count / 2) {
        for (int i = 0; i < count; ++i) {
            products[i] = circuit_add(group, products[2*i], products[2*i+1]);
            group = group + 1;
        }
    }
    output[0] = circuit_clip(circuit_round_shift(products[0],6),0,255);
}
