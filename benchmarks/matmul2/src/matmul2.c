#include "circuit_intrinsics.h"

/* Both A and B are runtime matrices: input[0:4] is A and input[4:8] is B,
 * row-major. Eight genuine variable products, four add nodes. Each product is
 * rounded /32 to fit the signed12 adder; each sum is rounded /16 for byte
 * output (overall gain approximately 1/512). This quantization is also part
 * of the all-exact reference. No constant matrix substitution is made.
 */
void matmul2_kernel(int input[8], double output[4]) {
    for (int row = 0; row < 2; ++row) {
        for (int col = 0; col < 2; ++col) {
            int first = input[2*row] * input[4+col];
            int second = input[2*row+1] * input[6+col];
            first = circuit_round_shift(first,5);
            second = circuit_round_shift(second,5);
            int sum = circuit_add(2*row+col,first,second);
            output[2*row+col] = circuit_clip(circuit_round_shift(sum,4),0,255);
        }
    }
}
