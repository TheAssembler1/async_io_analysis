/* NPB EP-style kernel (Embarrassingly Parallel) for aio_bench --kernel ep.
 *
 * Written from the NAS Parallel Benchmarks specification (D. Bailey et al., "The NAS Parallel
 * Benchmarks", RNR-94-007 / NAS-95-020, and the NPB 3.x EP description), not copied from the NPB
 * sources:
 *   - pseudorandom numbers from the NPB linear congruential generator
 *     x_{k+1} = a * x_k mod 2^46, a = 5^13, r_k = 2^-46 x_k, seed 271828183, computed in double
 *     precision by splitting the operands into 23-bit halves (the NPB "randlc" method);
 *   - pairs (x, y) = (2 r_1 - 1, 2 r_2 - 1); with t = x^2 + y^2 <= 1, the Marsaglia polar method gives
 *     two Gaussian deviates X = x sqrt(-2 ln t / t), Y = y sqrt(-2 ln t / t); their sums are kept and
 *     they are counted in square annuli l = floor(max(|X|, |Y|)), l = 0..9.
 * One unit = one batch of 2^16 pairs (NPB's NK = 2^16 per batch).  Scalar FP and integer work in
 * registers: the only memory is the 2^17-double random buffer (1 MiB, cache resident) and 10
 * counters, and there is no communication (NPB's final reduction is not needed here).
 * Each rank starts from the NPB seed advanced by its rank, so ranks do not share a stream. */
#include "../aio_bench.h"
#include <math.h>
#include <stdlib.h>

#define EP_MK 16
#define EP_NK (1 << EP_MK)
#define EP_NQ 10

static const double r23 = 1.1920928955078125e-07, t23 = 8388608.0;           /* 2^-23, 2^23 */
static const double r46 = r23 * r23, t46 = t23 * t23;                        /* 2^-46, 2^46 */
static const double ep_a = 1220703125.0;                                     /* 5^13 */

static double ep_x, ep_buf[2 * EP_NK], ep_q[EP_NQ];
static volatile double ep_sink;

/* x <- a * x mod 2^46 for n numbers, writing r = 2^-46 x into y (the NPB vranlc recurrence). */
static void ep_vranlc(int n, double *x, double a, double *y)
{
    double t1 = r23 * a, a1 = (int)t1, a2 = a - t23 * a1, z, t2, t3, t4, x1, x2;
    for (int i = 0; i < n; i++) {
        t1 = r23 * *x; x1 = (int)t1; x2 = *x - t23 * x1;
        t1 = a1 * x2 + a2 * x1;
        t2 = (int)(r23 * t1);
        z = t1 - t23 * t2;
        t3 = t23 * z + a2 * x2;
        t4 = (int)(r46 * t3);
        *x = t3 - t46 * t4;
        y[i] = r46 * *x;
    }
}

void ep_setup(int rank)
{
    double y;
    ep_x = 271828183.0;
    for (int i = 0; i < rank % 4096; i++) ep_vranlc(1, &ep_x, ep_a, &y);
    for (int i = 0; i < EP_NQ; i++) ep_q[i] = 0;
}

void ep_run(long batches)
{
    double sx = 0, sy = 0;
    for (long b = 0; b < batches; b++) {
        ep_vranlc(2 * EP_NK, &ep_x, ep_a, ep_buf);
        for (int i = 0; i < EP_NK; i++) {
            double x = 2.0 * ep_buf[2 * i] - 1.0, y = 2.0 * ep_buf[2 * i + 1] - 1.0;
            double t = x * x + y * y;
            if (t <= 1.0 && t > 0.0) {
                double f = sqrt(-2.0 * log(t) / t), X = x * f, Y = y * f;
                int l = (int)fmax(fabs(X), fabs(Y));
                if (l < EP_NQ) ep_q[l] += 1.0;
                sx += X; sy += Y;
            }
        }
    }
    ep_sink = sx + sy + ep_q[0];
}
