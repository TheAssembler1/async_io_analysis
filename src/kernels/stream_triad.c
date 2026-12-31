/*-----------------------------------------------------------------------*/
/* Program: STREAM                                                       */
/* Revision: $Id: stream.c,v 5.10 2013/01/17 16:01:06 mccalpin Exp mccalpin $ */
/* Original code developed by John D. McCalpin                           */
/* Programmers: John D. McCalpin                                         */
/*              Joe R. Zagar                                             */
/*                                                                       */
/* This program measures memory transfer rates in MB/s for simple        */
/* computational kernels coded in C.                                     */
/*-----------------------------------------------------------------------*/
/* Copyright 1991-2013: John D. McCalpin                                 */
/*-----------------------------------------------------------------------*/
/* License:                                                              */
/*  1. You are free to use this program and/or to redistribute           */
/*     this program.                                                     */
/*  2. You are free to modify this program for your own use,             */
/*     including commercial use, subject to the publication              */
/*     restrictions in item 3.                                           */
/*  3. You are free to publish results obtained from running this        */
/*     program, or from works that you derive from this program,         */
/*     with the following limitations:                                   */
/*     3a. In order to be referred to as "STREAM benchmark results",     */
/*         published results must be in conformance to the STREAM        */
/*         Run Rules, (briefly reviewed below) published at              */
/*         http://www.cs.virginia.edu/stream/ref.html                    */
/*         and incorporated herein by reference.                         */
/*         As the copyright holder, John McCalpin retains the            */
/*         right to determine conformity with the Run Rules.             */
/*     3b. Results based on modified source code or on runs not in       */
/*         accordance with the STREAM Run Rules must be clearly          */
/*         labelled whenever they are published.  Examples of            */
/*         proper labelling include:                                     */
/*           "tuned STREAM benchmark results"                            */
/*           "based on a variant of the STREAM benchmark code"           */
/*         Other comparable, clear, and reasonable labelling is          */
/*         acceptable.                                                   */
/*     3c. Submission of results to the STREAM benchmark web site        */
/*         is encouraged, but not required.                              */
/*  4. Use of this program or creation of derived works based on this    */
/*     program constitutes acceptance of these licensing restrictions.   */
/*  5. Absolutely no warranty is expressed or implied.                   */
/*-----------------------------------------------------------------------*/
/* aio_bench: derived work "based on a variant of the STREAM benchmark
 * code".  Vendored from https://github.com/jeffhammond/STREAM stream.c
 * (rev 5.10), commit 6703f7504a38a8da96b353cadafa64d3c2d7a2d3.
 * Taken verbatim: array initialisation (a=1, b=2, c=0, then a*=2.0E0),
 * scalar = 3.0, and the Triad loop  a[j] = b[j]+scalar*c[j];
 * Changed: static arrays -> heap arrays of runtime size STREAM_ARRAY_SIZE
 * (per MPI rank; choose >= 4x the rank's LLC share), only the Triad kernel
 * is run (one aio_bench work unit = one Triad sweep), no OpenMP (one rank
 * per core), timing/validation removed.  Results are not "STREAM benchmark
 * results". */
#include "../aio_bench.h"
#include <stdlib.h>

#ifndef STREAM_TYPE
#define STREAM_TYPE double
#endif

static long STREAM_ARRAY_SIZE = 4L << 20;
static STREAM_TYPE *a, *b, *c;

void stream_setup(long n)
{
    long j;
    if (n > 0) STREAM_ARRAY_SIZE = n;
    if (posix_memalign((void **)&a, 64, STREAM_ARRAY_SIZE * sizeof(STREAM_TYPE)) ||
        posix_memalign((void **)&b, 64, STREAM_ARRAY_SIZE * sizeof(STREAM_TYPE)) ||
        posix_memalign((void **)&c, 64, STREAM_ARRAY_SIZE * sizeof(STREAM_TYPE)))
        MPI_Abort(MPI_COMM_WORLD, 1);
    for (j = 0; j < STREAM_ARRAY_SIZE; j++) {
        a[j] = 1.0;
        b[j] = 2.0;
        c[j] = 0.0;
    }
    for (j = 0; j < STREAM_ARRAY_SIZE; j++)
        a[j] = 2.0E0 * a[j];
}

/* aio_bench: bytes one Triad sweep moves, STREAM's own accounting
 * (2 reads + 1 write of STREAM_TYPE per element; write-allocate traffic not counted). */
double stream_bytes_per_sweep(void) { return 3.0 * sizeof(STREAM_TYPE) * (double)STREAM_ARRAY_SIZE; }

void stream_triad_run(long ntimes)
{
    long j, k;
    STREAM_TYPE scalar = 3.0;
    for (k = 0; k < ntimes; k++) {
        for (j = 0; j < STREAM_ARRAY_SIZE; j++)
            a[j] = b[j] + scalar * c[j];
        __asm__ volatile("" ::: "memory"); /* keep every sweep */
    }
}
