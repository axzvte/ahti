#include "circuit_intrinsics.h"

/* Horizontal seven-tap FIR, h = [1,6,15,20,15,6,1] / 64.
 * Input is a seven-pixel window. The frame wrapper retains the three border
 * pixels at either end of each row, matching the software interior rule.
 */
void fir7_kernel(int input[7], double output[1]) {
    int outer = circuit_add(0, input[0], input[6]);
    int middle = circuit_add(1, input[1], input[5]);
    int inner = circuit_add(2, input[2], input[4]);
    int sum = outer + 6 * middle + 15 * inner + 20 * input[3];
    output[0] = circuit_clip(circuit_round_shift(sum, 6), 0, 255);
}
