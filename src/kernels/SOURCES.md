# Vendored compute kernels

The first three are public benchmark codes; only the computational core is taken and
wrapped as `setup(size)` / `run(units)` for aio_bench (one work unit per call
iteration, fixed work per unit). Every file keeps the upstream header/license and
states exactly what was taken and what was changed.

| kernel (`--kernel`) | file | upstream repo | commit | license | taken |
|---|---|---|---|---|---|
| `dgemm` | `mt_dgemm.c` | https://github.com/jennfshr/mt-dgemm (`src/mt-dgemm.c`; APEX/Crossroads "mt-dgemm" benchmark, NERSC/LANL/SNL) | `c08883f083017d114b0fe688b35cb8a66623e9b6` (2024-03-18) | none stated upstream (public APEX benchmark distribution) | matrix init (A=2, B=0.5, C=1), alpha=beta=1, the `USE_CBLAS` vendor-region call `cblas_dgemm(RowMajor, NoTrans, NoTrans, N,N,N, ...)`; unit = one repeat; N knob `--dgemm-n` (default 256 = mt-dgemm default) |
| `stream` | `stream_triad.c` | https://github.com/jeffhammond/STREAM (`stream.c` rev 5.10, J. D. McCalpin) | `6703f7504a38a8da96b353cadafa64d3c2d7a2d3` (2025-02-17) | STREAM license (in file header; results must be labelled "based on a variant of the STREAM benchmark code") | array init, scalar=3.0, Triad loop `a[j] = b[j]+scalar*c[j]`; heap arrays of `--stream-n` elements per rank (default 4 Mi doubles = 32 MiB/array); no OpenMP; unit = one sweep |
| `halo` | `minighost_bspma.c` | https://github.com/Mantevo/miniGhost (`ref/`, miniGhost 1.0.1) | `c2102b521568a74862fa5abb074b1fc8041fc222` (2016-10-06) | LGPL (file headers: v2.1 or later; repo LICENSE: LGPL-3.0) | C translation of the BSPMA 3D7PT time step: MG_INIT neighbours (non-periodic), MG_IRECV, MG_PACK (faces incl. ghost corners, all NVARS per message), MG_SEND_BSPMA, MG_UNPACK_BSPMA/MG_GET_FACE (MPI_WAITANY), MG_STENCIL_3D7PT, MG_SUM_GRID (allreduce per variable), DRIVER_BSPMA loop order; knobs `--mg-n` (local NX=NY=NZ, default 100) and `--mg-vars` (default 5); unit = one time step |
| `ep` | `npb_ep.c` | NAS Parallel Benchmarks EP (D. H. Bailey et al., "The NAS Parallel Benchmarks", RNR-94-007, NASA Ames 1994; NPB 3.x, https://www.nas.nasa.gov/software/npb.html) | written from the specification, no NPB source copied | n/a | NPB LCG (a = 5^13, mod 2^46, seed 271828183, 23-bit split double arithmetic), Marsaglia polar Gaussian pairs, 10 square annuli; unit = one batch of 2^16 pairs (NPB NK); per-rank stream = seed advanced by rank; no final reduction. Checked against the NPB class S verification sums (sx -3.247834652034740e3, sy -6.958407078382297e3: agree to 1e-15) |

Not taken from miniGhost: spike insertion, boundary flux accounting (Dirichlet ghosts stay 0),
error checks, checkpointing, profiling, OpenMP, SVAF and other stencils; the PE grid comes from
`MPI_Dims_create` instead of `--npx/--npy/--npz`.

BLAS for mt-dgemm is chosen at build time (`make BLAS=openblas|libsci`); run one BLAS thread per
rank (`OPENBLAS_NUM_THREADS=1`, set by bench/synthetic/run.sh; cray-libsci is single-threaded
unless linked with OpenMP).
