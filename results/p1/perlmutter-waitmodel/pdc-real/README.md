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
