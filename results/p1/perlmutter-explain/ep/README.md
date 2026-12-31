# EP: a second compute-bound kernel (1-node check, Perlmutter, Dec 29)

Kernel `ep` (src/kernels/npb_ep.c, commit ddcd633f): NPB EP written from the NPB specification (Bailey et al., RNR-94-007):
NPB LCG (a = 5^13, mod 2^46), Marsaglia polar Gaussian pairs in 10 annuli, unit = 2^16 pairs. It reproduces the NPB class S
verification sums (sx, sy) to 1e-15.

Job ep-chk-n1 64162330 (m1248, debug, 1 node, 32 ranks, 256 MiB per rank, 2:1, 3 steps, every system's async thread on
the shared core, PDC servers 4 per node); DGEMM and STREAM sync/async HDF5 in the same job for comparison. All rc 0.
`python3 epchk.py runs EPCHK-W-000{1..6}-N1 EPCHK-D-001{1,2}-N1 EPCHK-S-002{1,2}-N1 > ep_check.md`. Steps 2-3 (step 1
dropped). Inflation = async compute - sync compute of the same kernel and DM; bg CPU = background-thread CPU time during
compute of the slowest rank. LLC-miss BW = LLC misses x 64 B / compute time x 32 ranks.

| cfg | kernel | DM | mode | compute s | alone s | inflation s (vs sync) | bg CPU slowest rank s | IPC | LLC miss/kinst | LLC-miss BW GB/s/node | IPC alone | LLC/kinst alone |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| EPCHK-W-0001-N1 | ep | hdf5 | sync | 13.446 | 13.435 | nan | 0.000 | 0.72 | 0.079 | 0.36 | 0.7210249093 | 0.0796750591 |
| EPCHK-W-0002-N1 | ep | hdf5 | async | 19.889 | 14.536 | 6.442 | 6.272 | 0.72 | 0.083 | 0.26 | 0.7193942732 | 0.07934390459 |
| EPCHK-W-0003-N1 | ep | adios2 | sync | 13.442 | 13.438 | nan | 0.000 | 0.72 | 0.079 | 0.36 | 0.7209851071 | 0.07953968028 |
| EPCHK-W-0004-N1 | ep | adios2 | async | 15.921 | 13.430 | 2.479 | 2.472 | 0.72 | 0.077 | 0.30 | 0.7212705023 | 0.07977034131 |
| EPCHK-W-0005-N1 | ep | pdc | sync | 16.150 | 13.488 | nan | 0.000 | 0.72 | 0.079 | 0.30 | 0.7215662513 | 0.07884003664 |
| EPCHK-W-0006-N1 | ep | pdc | async | 16.439 | 13.643 | 0.289 | 0.056 | 0.72 | 0.073 | 0.27 | 0.7210402509 | 0.07962812321 |
| EPCHK-D-0011-N1 | dgemm | hdf5 | sync | 13.314 | 13.304 | nan | 0.000 | 3.47 | 7.351 | 161.88 | 3.471550864 | 7.298667987 |
| EPCHK-D-0012-N1 | dgemm | hdf5 | async | 19.351 | 13.290 | 6.036 | 5.885 | 3.45 | 7.092 | 107.46 | 3.470381728 | 7.302212047 |
| EPCHK-S-0021-N1 | stream | hdf5 | sync | 13.558 | 13.554 | nan | 0.000 | 0.71 | 2.019 | 9.04 | 0.7118223889 | 1.949979026 |
| EPCHK-S-0022-N1 | stream | hdf5 | async | 19.161 | 13.644 | 5.603 | 7.365 | 1.04 | 2.477 | 7.84 | 0.7085706372 | 2.090425878 |

- MEASURED: EP's compute inflation equals the background CPU time on the shared core, as for DGEMM: HDF5 6.44 s vs
  6.27 s (DGEMM 6.04 vs 5.89), ADIOS2 2.48 vs 2.47. PDC 0.29 vs 0.06: the PDC servers are separate processes, so their
  CPU is not in the client's background-thread time.
- MEASURED: EP is compute-bound with almost no memory traffic: IPC 0.72, 0.08 LLC misses per 1000 instructions,
  0.3 GB/s per node of LLC-miss traffic, against DGEMM 7.3 misses/kinst and 162 GB/s, and STREAM 2.0 misses/kinst.
  The counters are the same with and without async I/O (IPC 0.72 in every EP run).
- Caveat: LLC-miss traffic undercounts STREAM (hardware prefetches are not counted as misses), so the STREAM column
  is not its real bandwidth; it is only there to place EP. 1 run, 3 steps, 1 node.
