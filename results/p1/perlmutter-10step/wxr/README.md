# wxr: WarpX async on a reserved core, 1-16 nodes (Perlmutter GPU, m1248_g)

Export of `$PSCRATCH/aio_p1/m1248/wxr`: wxr-n1 63893046, wxr-n2 63893047, wxr-n4 63893048, wxr-n8 63893049,
wxr-n16 63893058 (6-10 min each; 4.9 GPU-node-h in all); all 20 runs rc 0. WarpX, 4 ranks/node, 10 outputs of 10 PIC
steps, HDF5 and ADIOS2. Each job runs the sync config (T3-00xx) and the async config with the background thread on a
reserved core (T3-00xx-RES) in the same allocation. `wxr_steady.py` (run from results/p1) makes `wxr_steady.csv`:
steady output steps 2-9, step 1, total, and the speedups against the same-job sync, next to the original shared-
placement async speedups from `../../perlmutter-explain/warpx/warpx_steady.csv` (aio_bind shared; 1 run each).

Speedup = sync / async. Step = compute + io_issue + io_wait + datamove per output step.

| DM | nodes | sync step s | RES async step s | RES speedup steady | RES speedup step 1 | RES speedup total | shared async speedup steady (orig) | shared total (orig) |
|---|---|---|---|---|---|---|---|---|
| ADIOS2 | 1 | 4.22 | 3.39 | 1.243 | 2.585 | 1.211 | 0.972 | 0.957 |
| ADIOS2 | 2 | 4.28 | 3.50 | 1.223 | 2.164 | 1.191 | 0.951 | 0.941 |
| ADIOS2 | 4 | 4.43 | 3.60 | 1.230 | 2.199 | 1.200 | 0.840 | 0.818 |
| ADIOS2 | 8 | 4.54 | 3.82 | 1.190 | 2.146 | 1.160 | 0.917 | 0.871 |
| ADIOS2 | 16 | 4.77 | 3.71 | 1.287 | 2.275 | 1.254 | 0.921 | 0.855 |
| HDF5 | 1 | 8.60 | 8.85 | 0.971 | 3.659 | 0.938 | 0.664 | 0.667 |
| HDF5 | 2 | 16.86 | 17.93 | 0.940 | 4.767 | 0.917 | 0.655 | 0.649 |
| HDF5 | 4 | 17.18 | 17.64 | 0.974 | 6.390 | 0.917 | 0.646 | 0.629 |
| HDF5 | 8 | 16.70 | 16.99 | 0.983 | 4.707 | 0.916 | 0.557 | 0.543 |
| HDF5 | 16 | 17.40 | 17.02 | 1.022 | 4.877 | 0.928 | 0.537 | 0.522 |

- MEASURED: moving the background thread to a reserved core turns WarpX async from a loss into a gain for ADIOS2
  (steady 1.19-1.29x, total 1.16-1.25x, against 0.84-0.97x steady on the shared core) at every node count.
- MEASURED: for HDF5 it removes most of the loss (steady 0.94-1.02x against 0.54-0.66x shared), but async does not
  win: an output step computes only 0.7-1.8 s while the background write takes about 15 s from 2 nodes on, so the next
  output waits for it (io_wait 14.3-15.3 s per step). Step 1 is 3.7-6.4x faster (nothing to wait for yet); the total
  is 0.92-0.94x because the last write is waited for at the end.
- Caveat: 1 run per point in both placements; the original shared runs come from an earlier job (different nodes and
  time), the RES speedups use the same-job sync.
