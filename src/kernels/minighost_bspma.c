/* ************************************************************************
 *
 *               miniGhost: stencil computations with boundary exchange.
 *                 Copyright (2012) Sandia Corporation
 *
 * Under terms of Contract DE-AC04-94AL85000, there is a non-exclusive
 * license for use of this work by or on behalf of the U.S. Government.
 *
 * This library is free software; you can redistribute it and/or modify
 * it under the terms of the GNU Lesser General Public License as
 * published by the Free Software Foundation; either version 2.1 of the
 * License, or (at your option) any later version.
 *
 * This library is distributed in the hope that it will be useful, but
 * WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
 * Lesser General Public License for more details.
 *
 * You should have received a copy of the GNU Lesser General Public
 * License along with this library; if not, write to the Free Software
 * Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA 02111-1307
 * USA
 * Questions? Contact Richard F. Barrett (rfbarre@sandia.gov) or
 *                    Michael A. Heroux (maherou@sandia.gov)
 *
 * ************************************************************************
 *
 * aio_bench "Halo" kernel: C translation of the miniGhost (Mantevo) BSPMA
 * time step for the 3D 7-point stencil.  This file is a modified version of
 * miniGhost and is distributed under the LGPL (v2.1 or later, as in the
 * upstream file headers; the repository LICENSE file is LGPL-3.0).
 *   Upstream: https://github.com/Mantevo/miniGhost  ref/
 *   commit c2102b521568a74862fa5abb074b1fc8041fc222 (miniGhost 1.0.1)
 * Translated (same loop order, buffer layout and message structure):
 *   MG_UTILS.F    MG_INIT          logical PE grid and non-periodic NEIGHBORS
 *   MG_IRECV.F    MG_IRECV         pre-posted MPI_IRECV from every neighbour
 *   MG_PACK.F     MG_PACK          faces incl. ghost corners, all NVARS per message
 *   MG_SEND_BSPMA.F                one MPI_ISEND per neighbour (BSPMA)
 *   MG_UNPACK_BSPMA.F / MG_GET_FACE.F   MPI_WAITANY + unpack into ghost planes
 *   MG_STENCIL_COMPS.F MG_STENCIL_3D7PT  WORK = 7-point average / SEVEN; GRID = WORK
 *   MG_SUM_GRID.F  MG_SUM_GRID     local sum + MPI_ALLREDUCE per variable
 *   DRIVER_BSPMA.F                 per time step: BSPMA exchange, then for
 *                                  every variable stencil + grid sum (percent_sum=100)
 * Not taken: spike insertion, boundary flux accumulation (Dirichlet ghosts
 * stay at their initial value 0), error checking, checkpointing, profiling,
 * OpenMP, the SVAF strategy and the other stencils.  The PE grid comes from
 * MPI_Dims_create instead of --npx/--npy/--npz.  One aio_bench work unit =
 * one miniGhost time step. */
#include "../aio_bench.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef double MG_REAL;

/* MG_CONSTANTS: neighbour indices. */
enum { BACK, FRONT, EAST, WEST, NORTH, SOUTH, MAX_NUM_NEIGHBORS };

static int NX, NY, NZ, NVARS, MYPE, NUMPES;
static MPI_Comm MPI_COMM_MG;
static int NEIGHBORS[MAX_NUM_NEIGHBORS];
static MG_REAL *GRID, *WORK;                     /* GRID(0:NX+1,0:NY+1,0:NZ+1,1:NVARS) */
static MG_REAL *SEND_BUFFER[MAX_NUM_NEIGHBORS], *RECV_BUFFER[MAX_NUM_NEIGHBORS];
static int COUNT_SEND[MAX_NUM_NEIGHBORS];
static MPI_Request MSG_REQS[2 * MAX_NUM_NEIGHBORS]; /* recvs, then sends */
static volatile MG_REAL GSUM;
/* aio_bench: cumulative seconds in MPI (Irecv/Isend posting, Waitany,
 * Allreduce) and in minighost_run, for the halo_mpi_s / halo_stencil_s split.
 * MG_ALLRED_S: the grid-sum Allreduce part of MG_MPI_S alone (halo_allreduce_s;
 * it stays included in MG_MPI_S, so halo_mpi_s keeps its meaning). */
static double MG_MPI_S, MG_RUN_S, MG_ALLRED_S;

void minighost_times(double *mpi_s, double *run_s, double *allred_s)
{
    *mpi_s = MG_MPI_S;
    *run_s = MG_RUN_S;
    *allred_s = MG_ALLRED_S;
}

/* Fortran column-major GRID(I,J,K) of one variable. */
#define G(g, I, J, K) (g)[(size_t)(I) + (size_t)(NX + 2) * ((size_t)(J) + (size_t)(NY + 2) * (size_t)(K))]
#define VAR(ivar) (GRID + (size_t)(ivar) * (NX + 2) * (NY + 2) * (NZ + 2))

static size_t face_size(int d)
{
    if (d == BACK || d == FRONT) return (size_t)(NX + 2) * (NY + 2);
    if (d == EAST || d == WEST) return (size_t)(NY + 2) * (NZ + 2);
    return (size_t)(NX + 2) * (NZ + 2);
}

void minighost_setup(MPI_Comm comm, int n, int nvars)
{
    int dims[3] = {0, 0, 0}, NPX, NPY, NPZ, MYPX, MYPY, MYPZ;
    NX = NY = NZ = n > 0 ? n : 100;
    NVARS = nvars > 0 ? nvars : 5;
    MPI_Comm_dup(comm, &MPI_COMM_MG);
    MPI_Comm_rank(MPI_COMM_MG, &MYPE);
    MPI_Comm_size(MPI_COMM_MG, &NUMPES);
    MPI_Dims_create(NUMPES, 3, dims);
    NPX = dims[0]; NPY = dims[1]; NPZ = dims[2];
    /* MG_INIT */
    int MYPE_XY = MYPE % (NPX * NPY);
    MYPY = MYPE_XY / NPX;
    MYPX = MYPE_XY % NPX;
    MYPZ = MYPE / (NPX * NPY);
    for (int d = 0; d < MAX_NUM_NEIGHBORS; d++) NEIGHBORS[d] = -1;
    if (MYPY != 0) NEIGHBORS[SOUTH] = MYPE - NPX;
    if (MYPY != NPY - 1) NEIGHBORS[NORTH] = MYPE + NPX;
    if (MYPX != 0) NEIGHBORS[WEST] = MYPE - 1;
    if (MYPX != NPX - 1) NEIGHBORS[EAST] = MYPE + 1;
    if (MYPZ != 0) NEIGHBORS[BACK] = MYPE - (NPX * NPY);
    if (MYPZ != NPZ - 1) NEIGHBORS[FRONT] = MYPE + (NPX * NPY);

    size_t cells = (size_t)(NX + 2) * (NY + 2) * (NZ + 2);
    GRID = calloc(cells * NVARS, sizeof(MG_REAL));
    WORK = calloc(cells, sizeof(MG_REAL));
    if (!GRID || !WORK) MPI_Abort(comm, 1);
    /* Random initial values in the interior (miniGhost debug_grid = 0). */
    uint64_t x = 88172645463325252ULL + (uint64_t)MYPE;
    for (int iv = 0; iv < NVARS; iv++)
        for (int k = 1; k <= NZ; k++)
            for (int j = 1; j <= NY; j++)
                for (int i = 1; i <= NX; i++) {
                    x ^= x << 13; x ^= x >> 7; x ^= x << 17;
                    G(VAR(iv), i, j, k) = (MG_REAL)(x >> 11) * (1.0 / 9007199254740992.0);
                }
    for (int d = 0; d < MAX_NUM_NEIGHBORS; d++) {
        SEND_BUFFER[d] = malloc(face_size(d) * NVARS * sizeof(MG_REAL));
        RECV_BUFFER[d] = malloc(face_size(d) * NVARS * sizeof(MG_REAL));
    }
}

/* MG_IRECV: the message from neighbour d was sent to its face facing us,
 * i.e. with the opposite direction as tag. */
static void MG_IRECV(void)
{
    for (int d = 0; d < MAX_NUM_NEIGHBORS; d++) {
        MSG_REQS[d] = MPI_REQUEST_NULL;
        if (NEIGHBORS[d] != -1)
            MPI_Irecv(RECV_BUFFER[d], (int)(face_size(d) * NVARS), MPI_DOUBLE, NEIGHBORS[d],
                      d ^ 1, MPI_COMM_MG, &MSG_REQS[d]);
    }
}

/* MG_PACK: one variable appended to every send buffer. */
static void MG_PACK(const MG_REAL *grid)
{
    int I, J, K;
    if (NEIGHBORS[BACK] != -1) {
        for (J = 0; J <= NY + 1; J++)
            for (I = 0; I <= NX + 1; I++)
                SEND_BUFFER[BACK][COUNT_SEND[BACK] + J * (NX + 2) + I] = G(grid, I, J, 1);
        COUNT_SEND[BACK] += (NX + 2) * (NY + 2);
    }
    if (NEIGHBORS[FRONT] != -1) {
        for (J = 0; J <= NY + 1; J++)
            for (I = 0; I <= NX + 1; I++)
                SEND_BUFFER[FRONT][COUNT_SEND[FRONT] + J * (NX + 2) + I] = G(grid, I, J, NZ);
        COUNT_SEND[FRONT] += (NX + 2) * (NY + 2);
    }
    if (NEIGHBORS[EAST] != -1) {
        for (K = 0; K <= NZ + 1; K++)
            for (J = 0; J <= NY + 1; J++)
                SEND_BUFFER[EAST][COUNT_SEND[EAST] + K * (NY + 2) + J] = G(grid, NX, J, K);
        COUNT_SEND[EAST] += (NZ + 2) * (NY + 2);
    }
    if (NEIGHBORS[WEST] != -1) {
        for (K = 0; K <= NZ + 1; K++)
            for (J = 0; J <= NY + 1; J++)
                SEND_BUFFER[WEST][COUNT_SEND[WEST] + K * (NY + 2) + J] = G(grid, 1, J, K);
        COUNT_SEND[WEST] += (NZ + 2) * (NY + 2);
    }
    if (NEIGHBORS[NORTH] != -1) {
        for (K = 0; K <= NZ + 1; K++)
            for (I = 0; I <= NX + 1; I++)
                SEND_BUFFER[NORTH][COUNT_SEND[NORTH] + K * (NX + 2) + I] = G(grid, I, NY, K);
        COUNT_SEND[NORTH] += (NZ + 2) * (NX + 2);
    }
    if (NEIGHBORS[SOUTH] != -1) {
        for (K = 0; K <= NZ + 1; K++)
            for (I = 0; I <= NX + 1; I++)
                SEND_BUFFER[SOUTH][COUNT_SEND[SOUTH] + K * (NX + 2) + I] = G(grid, I, 1, K);
        COUNT_SEND[SOUTH] += (NZ + 2) * (NX + 2);
    }
}

/* MG_SEND_BSPMA */
static void MG_SEND_BSPMA(void)
{
    for (int d = 0; d < MAX_NUM_NEIGHBORS; d++) {
        MSG_REQS[MAX_NUM_NEIGHBORS + d] = MPI_REQUEST_NULL;
        if (NEIGHBORS[d] != -1)
            MPI_Isend(SEND_BUFFER[d], COUNT_SEND[d], MPI_DOUBLE, NEIGHBORS[d], d, MPI_COMM_MG,
                      &MSG_REQS[MAX_NUM_NEIGHBORS + d]);
    }
}

/* MG_GET_FACE: received face of neighbour `which` into the ghost plane. */
static void MG_GET_FACE(MG_REAL *grid, int which, size_t *offset)
{
    const MG_REAL *r = RECV_BUFFER[which] + *offset;
    int I, J, K;
    switch (which) {
    case BACK:
        for (J = 0; J <= NY + 1; J++)
            for (I = 0; I <= NX + 1; I++) G(grid, I, J, 0) = r[J * (NX + 2) + I];
        break;
    case FRONT:
        for (J = 0; J <= NY + 1; J++)
            for (I = 0; I <= NX + 1; I++) G(grid, I, J, NZ + 1) = r[J * (NX + 2) + I];
        break;
    case EAST:
        for (K = 0; K <= NZ + 1; K++)
            for (J = 0; J <= NY + 1; J++) G(grid, NX + 1, J, K) = r[K * (NY + 2) + J];
        break;
    case WEST:
        for (K = 0; K <= NZ + 1; K++)
            for (J = 0; J <= NY + 1; J++) G(grid, 0, J, K) = r[K * (NY + 2) + J];
        break;
    case NORTH:
        for (K = 0; K <= NZ + 1; K++)
            for (I = 0; I <= NX + 1; I++) G(grid, I, NY + 1, K) = r[K * (NX + 2) + I];
        break;
    case SOUTH:
        for (K = 0; K <= NZ + 1; K++)
            for (I = 0; I <= NX + 1; I++) G(grid, I, 0, K) = r[K * (NX + 2) + I];
        break;
    }
    *offset += face_size(which);
}

/* MG_UNPACK_BSPMA */
static void MG_UNPACK_BSPMA(void)
{
    for (int L = 0; L < 2 * MAX_NUM_NEIGHBORS; L++) {
        int IWHICH;
        double t0 = now();
        MPI_Waitany(2 * MAX_NUM_NEIGHBORS, MSG_REQS, &IWHICH, MPI_STATUS_IGNORE);
        MG_MPI_S += now() - t0;
        if (IWHICH == MPI_UNDEFINED) break;
        if (IWHICH < MAX_NUM_NEIGHBORS) {
            size_t OFFSET = 0;
            for (int IVAR = 0; IVAR < NVARS; IVAR++) MG_GET_FACE(VAR(IVAR), IWHICH, &OFFSET);
        }
    }
}

/* MG_BSPMA */
static void MG_BSPMA(void)
{
    if (NUMPES == 1) return;
    double t0 = now();
    MG_IRECV();
    MG_MPI_S += now() - t0;
    for (int d = 0; d < MAX_NUM_NEIGHBORS; d++) COUNT_SEND[d] = 0;
    for (int IVAR = 0; IVAR < NVARS; IVAR++) MG_PACK(VAR(IVAR));
    t0 = now();
    MG_SEND_BSPMA();
    MG_MPI_S += now() - t0;
    MG_UNPACK_BSPMA();
}

/* MG_STENCIL_3D7PT */
static void MG_STENCIL_3D7PT(MG_REAL *grid)
{
    const MG_REAL SEVEN = 7.0;
    int I, J, K;
    for (K = 1; K <= NZ; K++)
        for (J = 1; J <= NY; J++)
            for (I = 1; I <= NX; I++)
                G(WORK, I, J, K) = (G(grid, I, J, K - 1) +
                                    G(grid, I - 1, J, K) +
                                    G(grid, I, J - 1, K) + G(grid, I, J, K) + G(grid, I, J + 1, K)
                                    + G(grid, I + 1, J, K)
                                    + G(grid, I, J, K + 1)) / SEVEN;
    for (K = 1; K <= NZ; K++)
        for (J = 1; J <= NY; J++)
            for (I = 1; I <= NX; I++) G(grid, I, J, K) = G(WORK, I, J, K);
}

/* MG_SUM_GRID */
static MG_REAL MG_SUM_GRID(const MG_REAL *grid)
{
    MG_REAL LSUM = 0.0, gsum;
    for (int K = 1; K <= NZ; K++)
        for (int J = 1; J <= NY; J++)
            for (int I = 1; I <= NX; I++) LSUM += G(grid, I, J, K);
    double t0 = now();
    MPI_Allreduce(&LSUM, &gsum, 1, MPI_DOUBLE, MPI_SUM, MPI_COMM_MG);
    double dt = now() - t0;
    MG_MPI_S += dt;
    MG_ALLRED_S += dt;
    return gsum;
}

/* DRIVER_BSPMA time-step loop body. */
void minighost_run(long tsteps)
{
    double t0 = now();
    for (long TSTEP = 0; TSTEP < tsteps; TSTEP++) {
        MG_BSPMA();
        for (int IVAR = 0; IVAR < NVARS; IVAR++) {
            MG_STENCIL_3D7PT(VAR(IVAR));
            GSUM = MG_SUM_GRID(VAR(IVAR));
        }
    }
    MG_RUN_S += now() - t0;
}
