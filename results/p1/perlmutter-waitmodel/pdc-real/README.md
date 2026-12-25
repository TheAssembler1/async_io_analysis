# Real-system polling sweep, PDC: client and server progress loops

The predictions section was written and committed **before the sweep jobs ran**. Results are added below it afterwards.

## Question

As in `../hdf5-real/`: does compute inflation follow the CPU the waiting threads get, when the real sleep-to-poll ratio of PDC's loops is changed? And what does a slower loop cost the I/O? PDC's loops can already be set with `AIO_PDC_CLIENT_PROGRESS` and `AIO_PDC_SERVER_PROGRESS` = `"<timeout ms> <sleep us>"` (`bench/common/defaults.sh`; our patch `bench/deps/pdc-client-progress-timeout.patch`).

## Setup (1 node, m2621)

- DGEMM + VPIC-IO, 32 ranks, 256 MiB per rank (8 GiB per step), 2:1, 6 steps (steady steps 1–4).
- 4 PDC servers per node.
- Calibration is that of the earlier PDC sweep (`../pdc/`: compute alone 13.43 s).
- Binary: `build-xferlog`, with `AIO_PDC_XFER_LOG` on, so the client hand-off is timed.
- Loop settings: `spin` (0 0), `s10us`, `s100us`, `s1ms`, `s10ms` (0 ms timeout plus that sleep), and `upstream`:
  - client upstream = 100 ms `HG_Progress` timeout plus 1 ms sleep;
  - server upstream = PDC's own 200 ms loop.

| job | sweeps | the other loop | placement |
|---|---|---|---|
| `wm2-pdc-client` | client loop | server at the shared default (0 ms, 1 ms) | shared: client thread and servers on the ranks' cores |
| `wm2-pdc-server-sh` | server loop | client at the default (0 ms, 1 ms) | shared |
| `wm2-pdc-server-rs` | server loop | client at the default (0 ms, 1 ms) | reserved: servers and client thread on their own cores |

- Each job also has PDC sync. The server-shared `s1ms` point is the client job's `s1ms` run.
- Every setting runs beside DGEMM (`-dgemm`) and beside a sleep of the same length (`-sleep`, `AIO_KERNEL_FORCE=sleep`: no compute on the cores).
- Per setting, `wm2.py <results> P-` reports:
  - compute inflation and step time;
  - client progress-thread CPU and server CPU during compute (sampler; servers now included);
  - the CPU taken on each rank's core;
  - the hand-off (first issue → last rank's transfer_wait done) and its throughput;
  - server write completion (99% of the step's bytes through the servers' write()) and throughput = 8 GiB / (issue → server completion).

## Old sweep re-analysed (data from `../pdc/`, jobs 63666969/71; analysis written now, after those runs)

The old sweep recorded steps, server and client thread CPU and server wchar, so `wm2.py` gives the same columns except the hand-off: there was no `AIO_PDC_XFER_LOG` then. Results are in `old_pdc_dgemm.csv` and `old_pdc_stream.csv`.

**DGEMM:**

| client loop | client CPU / rank / step | CPU taken on the slowest rank's core | measured inflation (rank max) |
|---|---|---|---|
| sync | 0 | 2.73 s | 2.85 s |
| 0 0 (spin) | 13.38 s | 16.22 s | 16.29 s |
| 0 10 | 2.19 s | 4.99 s | 6.55 s |
| 0 100 | 0.88 s | 3.68 s | 4.32 s |
| 0 1000 | 0.12 s | 2.93 s | 2.94 s |
| upstream | 13.43 s | 16.24 s | 16.32 s |

- The slowest rank is one of the 4 that share a core with a PDC server, at 2.7–2.8 s of server CPU per step. So even sync PDC inflates the rank-max compute by the server's CPU.
- Spin, upstream and 1 ms match the CPU taken to within 0.1 s. The 10 µs and 100 µs sleeps cost 0.6–1.6 s more: wakeups, as in `../README.md`.
- Server completion is 7.6–8.0 s after issue for every client loop (throughput 1.07–1.13 GB/s), and 8.3 s in sync. The servers' idle flush sets it, not the client loop.

**STREAM:** the CPU taken does not predict the inflation (5.8 s for 12.1 s taken at spin), as in `../README.md`.

## Predictions for the new jobs (written before they ran; smoke test 63856875 only)

**P-P1, inflation = CPU taken on the slowest rank's core** (shared placement, DGEMM).
- Within 15% (or 0.3 s) for loops with sleeps of 1 ms or more, and for spin and upstream.
- Measured above predicted for 10 µs and 100 µs sleeps (wakeups).

**P-P2, client sweep.**
- Inflation order: spin ≈ upstream (about +13.5 s beyond sync) > s10us > s100us > s1ms ≈ s10ms ≈ sync + 0.1 s.
- The hand-off gets longer with the client sleep: s10ms should add more than 0.5 s to the about 1 s hand-off. Spin should be fastest, but with DGEMM the spinning thread gets only half a core.
- Server completion and its throughput are about the same for every client loop (within 10%), because the idle flush sets them.

**P-P3, server sweep, shared.**
- A spinning server takes half of its rank's core for the whole run. So the rank-max compute grows by about half the compute phase (about +6–7 s beyond the s1ms point), and the prediction from the CPU taken should match it.
- With 10 ms server sleeps the servers answer later: the hand-off is longer, and server completion probably later.

**P-P4, server sweep, reserved.**
- The inflation stays the same for every server loop (within 0.3 s), because the servers have their own cores.
- The hand-off is fastest with spinning servers (no wakeup delay) and slowest with 10 ms sleeps.

**P-P5, sharing vs polling (`-sleep` vs `-dgemm`).**
- Shared placement: the hand-off is faster with no compute beside it, by the most for the spin loops, which there get a whole core.
- Reserved: about the same in both.

## Pilot (jobs 63857303–05, 6 steps, 1 run per setting; not the final result)

`pilot_pdc.csv` (`wm2.py`). Every run rc 0, except that job 63857304 hit its 1 h limit during the last setting (server upstream, shared), so that setting has no pilot point. The full sweep has 3 shuffled repeats of 10 steps each, with all PDC settings in one job per repeat (`wm2f-pdc-r1..3`, 6.5 h limit).

**Compute-alone fix.** With busy server loops on the ranks' cores, the compute-alone measurement at the start of each launch is slowed too, because the servers are already running: 143 s instead of 13.4 s with spinning servers, 16.1 s with 10 µs, 14.9 s with 100 µs. `wm2.py` therefore also gives `infl_clean_s`, against the mean compute alone of the same repeat's reserved-placement DGEMM runs (13.43 s here), whose servers are on other cores.

**Inflation vs the CPU taken on the slowest rank's core** (clean reference, DGEMM):

| loop swept | spin | 10 µs | 100 µs | 1 ms | 10 ms | upstream | sync |
|---|---|---|---|---|---|---|---|
| client (shared): predicted / measured, s | 16.28 / 16.53 | 5.02 / 6.67 | 3.70 / 4.47 | 2.93 / 3.06 | 2.76 / 2.76 | 16.23 / 16.31 | 2.80 / 2.79 |
| server (shared) | 82.62 / 82.68 | 3.12 / 3.31 | 3.00 / 3.19 | (= client 1 ms) | 2.87 / 2.93 | not run | |
| server (reserved) | 0 / 0.18 | 0 / −0.02 | 0 / 0.01 | 0 / 0.16 | 0 / 0.02 | 0 / −0.01 | 0 / 0.07 |

**Hand-off** (the slowest rank, start_all → transfer done): 0.53–0.64 s in every setting, in both placements, beside DGEMM or beside a sleep.

- This contradicts P-P2 (I predicted that 10 ms client sleeps would add more than 0.5 s) and P-P4 (spin fastest).
- INFERRED: the logging thread's `PDCregion_transfer_wait_all` drives Mercury progress itself, so the progress thread's sleep does not delay it. The servers answer quickly in every loop setting.

**Hand-off measured from the first rank's issue (about 4 s beside DGEMM) is mostly issue skew.** The 4 ranks that share a core with a server finish compute about 3 s later. `handoff_rank_max_s` leaves that out.

**Server write throughput** (first byte → 99%):

| server loop | write throughput, GB/s | completion after issue |
|---|---|---|
| 1 ms or 10 ms | 2.5–3.5 | 7–7.8 s |
| spin, shared | 1.3 | 11.5–11.7 s |
| spin or upstream, reserved | 1.76 | about 9.5 s |
| 10 µs, shared | 2.3–2.7 | |

So a busy server loop lowers the servers' own write throughput, even on their own cores. The client loop does not change it (2.3–3.4 GB/s).

## Results (full sweep: 3 shuffled repeats × 10 steps, steady steps 2-9; `../full/`)

Jobs `wm2f-pdc-r1..3` (63875354, 63875360, 63875366), all 114 runs rc 0. DGEMM settings; values are the MEAN of the 3
runs with the min-max range (`../full/final_agg.csv`; every run in `../full/final_all.csv`). Inflation uses the clean
compute-alone reference. `cl-` sweeps the client progress loop, `sv-` the server loop; `sh` shared cores, `rs` servers
on reserved cores. Hand-off: the slowest rank, start_all → transfer done.

| setting | inflation, measured clean (range) | predicted | hand-off, slowest rank, s (range) | server write throughput, GB/s | server done after issue, s |
|---|---|---|---|---|---|
| cl-s100us-sh | 4.32 (4.264-4.353) | 3.66 | 0.59 (0.543-0.629) | 2.73 | 7.59 |
| cl-s10ms-sh | 2.79 (2.767-2.825) | 2.74 | 0.58 (0.56-0.601) | 2.64 | 7.71 |
| cl-s10us-sh | 6.64 (6.63-6.643) | 4.98 | 0.60 (0.577-0.643) | 2.60 | 7.69 |
| cl-s1ms-sh | 2.98 (2.91-3.025) | 2.88 | 0.58 (0.548-0.625) | 2.66 | 7.68 |
| cl-spin-sh | 16.30 (16.261-16.331) | 16.16 | 0.58 (0.545-0.599) | 2.78 | 7.59 |
| cl-upstream-sh | 16.31 (16.233-16.395) | 16.19 | 0.59 (0.557-0.606) | 2.78 | 7.58 |
| sv-s100us-rs | 0.11 (-0.004-0.255) | 0.00 | 0.61 (0.604-0.607) | 3.26 | 7.03 |
| sv-s100us-sh | 3.11 (3.07-3.169) | 2.99 | 0.58 (0.571-0.603) | 2.48 | 7.93 |
| sv-s10ms-rs | 0.12 (-0.033-0.225) | 0.00 | 0.60 (0.6-0.608) | 3.38 | 6.99 |
| sv-s10ms-sh | 2.97 (2.925-3.017) | 2.87 | 0.60 (0.569-0.646) | 2.62 | 7.76 |
| sv-s10us-rs | 0.03 (-0.01-0.076) | 0.00 | 0.61 (0.601-0.611) | 3.13 | 7.15 |
| sv-s10us-sh | 3.23 (3.189-3.28) | 3.07 | 0.61 (0.593-0.617) | 2.59 | 7.81 |
| sv-s1ms-rs | -0.02 (-0.041-0.001) | 0.00 | 0.61 (0.598-0.615) | 3.44 | 6.95 |
| sv-spin-rs | -0.02 (-0.021--0.006) | 0.00 | 0.60 (0.6-0.608) | 1.74 | 9.50 |
| sv-spin-sh | 70.37 (45.427-85.303) | 70.30 | 0.53 (0.526-0.534) | 1.34 | 11.68 |
| sv-upstream-rs | 0.03 (-0.026-0.065) | 0.00 | 0.61 (0.606-0.608) | 1.75 | 9.50 |
| sv-upstream-sh | 79.78 (74.221-84.54) | 79.66 | 0.53 (0.525-0.533) | 1.36 | 11.39 |
| sync-rs | 0.09 (-0.02-0.237) | 0.00 | 0.61 (0.603-0.613) | 1.75 | 9.53 |
| sync-sh | 2.83 (2.812-2.836) | 2.79 | 0.58 (0.575-0.593) | 2.71 | 7.60 |

- **P-P1 HELD.** 75 of 81 DGEMM runs (HDF5 and PDC) are within max(0.3 s, 15%) of the CPU taken on the slowest rank's
  core, including spin, upstream and server loops that take most of a core (70.4 vs 70.3 s; 79.8 vs 79.7 s). The 6
  misses are exactly the predicted ones: client loops with 10 µs (+1.6 to +1.7 s, every repeat) and 100 µs sleeps
  (+0.6 to +0.7 s). Server loops with the same sleeps miss by less (+0.12 to +0.17 s).
- **P-P2 HELD for inflation, FAILED for the hand-off.** Order: spin 16.30 ≈ upstream 16.31 > s10us 6.64 > s100us 4.32
  > s1ms 2.98 ≈ s10ms 2.79 ≈ sync 2.83 s; spin is 13.5 s beyond sync, as predicted. The hand-off is 0.58-0.60 s for
  every client loop; 10 ms sleeps add nothing (predicted > 0.5 s). Server throughput is within 7% across client loops
  (2.60-2.78 GB/s), as predicted.
- **P-P3 FAILED on size.** A spinning server on shared cores does not take half a core: inflation is 70.4 s (range
  45.4-85.3), not +6-7 s. The CPU-taken prediction still matches it run by run (70.3 s). With 10 ms server sleeps the
  hand-off is no longer (0.60 vs spin 0.53 s) and the servers finish no later (7.76 vs 11.68 s after issue).
- **P-P4 HELD for inflation, FAILED for the hand-off.** With servers on their own cores, inflation is −0.02 to 0.12 s
  for every server loop. The hand-off is 0.60-0.61 s for every loop; spin is not faster.
- **P-P5 FAILED for shared, HELD for reserved.** With no compute beside it, the hand-off is no faster (server spin 0.53
  vs 0.53 s; client spin 0.60 vs 0.58 s). Reserved: the same in both.
- MEASURED, not predicted: busy server loops lower the servers' own write throughput: spin or upstream 1.74-1.75 GB/s
  on reserved cores and 1.34-1.36 GB/s on shared ones, vs 3.1-3.4 GB/s with 10 µs-10 ms sleeps on reserved cores. The
  servers then finish 9.5 s (reserved) or 11.4-11.7 s (shared) after issue, vs 7.0 s.
