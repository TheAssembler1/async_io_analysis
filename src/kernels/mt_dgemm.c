/* mt-dgemm kernel, vendored from the APEX / Crossroads DGEMM benchmark
 * ("mt-dgemm", NERSC/LANL/SNL APEX benchmark suite).
 *   Upstream copy: https://github.com/jennfshr/mt-dgemm  src/mt-dgemm.c
 *   commit c08883f083017d114b0fe688b35cb8a66623e9b6 (2024-03-18)
 * The upstream file carries no license header; the APEX benchmarks were
 * distributed publicly by NERSC/LANL for procurement use.  Taken verbatim:
 * matrix initialisation (A=2.0, B=0.5, C=1.0), alpha = beta = 1.0, and the
 * vendor-modifiable region's USE_CBLAS call
 *     cblas_dgemm(CblasRowMajor, CblasNoTrans, CblasNoTrans,
 *                 N, N, N, alpha, matrixA, N, matrixB, N, beta, matrixC, N);
 * Changed: main() split into setup/run, one aio_bench work unit = one repeat
 * of the multiply, timing/reporting removed (aio_bench times the phase).
 * The BLAS is the vendor library chosen at build time (cray-libsci on HPC,
 * OpenBLAS locally); BLAS threading should be 1 thread per MPI rank. */
#include "../aio_bench.h"
#include <cblas.h>
#include <stdio.h>
#include <stdlib.h>

#define DGEMM_RESTRICT __restrict__

static int N = 256;
static double *DGEMM_RESTRICT matrixA, *DGEMM_RESTRICT matrixB, *DGEMM_RESTRICT matrixC;
static const double alpha = 1.0, beta = 1.0;

void mtdgemm_setup(int n)
{
    int i, j;
    N = n > 0 ? n : 256;
    if (N < 128) fprintf(stderr, "mt-dgemm: N (%d) is less than 128, the matrix is too small.\n", N);
    matrixA = (double *)malloc(sizeof(double) * N * N);
    matrixB = (double *)malloc(sizeof(double) * N * N);
    matrixC = (double *)malloc(sizeof(double) * N * N);
    if (!matrixA || !matrixB || !matrixC) MPI_Abort(MPI_COMM_WORLD, 1);
    for (i = 0; i < N; i++) {
        for (j = 0; j < N; j++) {
            matrixA[i * N + j] = 2.0;
            matrixB[i * N + j] = 0.5;
            matrixC[i * N + j] = 1.0;
        }
    }
}

void mtdgemm_run(long repeats)
{
    long r;
    for (r = 0; r < repeats; r++) {
        cblas_dgemm(CblasRowMajor, CblasNoTrans, CblasNoTrans,
                    N, N, N, alpha, matrixA, N, matrixB, N, beta, matrixC, N);
    }
}
