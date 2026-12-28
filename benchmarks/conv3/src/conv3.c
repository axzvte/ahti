#include "circuit_intrinsics.h"

/* Row-major 3x3 convolution, 9 products and 8 additions before synthesis.
 * Explicit normalized lowpass kernel. Input/window buffering is external,
 * following the existing Gaussian/Sobel area boundary.
 */
void conv3_kernel(int input[9], double output[1]) {
    const int coefficients[9] = {1,2,1,2,4,2,1,2,1};
    int products[9], pairs[4];
    for (int i = 0; i < 9; ++i)
        products[i] = input[i] * coefficients[i];
    for (int i = 0; i < 4; ++i)
        pairs[i] = circuit_add(i,products[2*i],products[2*i+1]);
    int upper = circuit_add(4,pairs[0],pairs[1]);
    int lower = circuit_add(5,pairs[2],pairs[3]);
    int total = circuit_add(6,upper,lower);
    total = circuit_add(7,total,products[8]);
    output[0] = circuit_clip(circuit_round_shift(total,4),0,255);
}
