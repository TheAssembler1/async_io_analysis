# Gap fills for the paper (Perlmutter)

## Memory bandwidth of the kernels alone (`membw/`, job 63707148, 8 nodes x 32 ranks, debug, ~0.5 node-h)

**Setup**
- Each kernel runs alone with no I/O, from `bench/synthetic/waitloop` with `--configs base --active-s 0`, 3 steps of
  20 s. Each rank runs under `perf stat` (`pw.sh`). Binding is the main runs' (shared placement, 4 cores per rank).
- Perlmutter does not let users read the DRAM counters. `perf_event_paranoid` is 2, so the `amd_df` (data fabric)
  events are "not supported" (`probe/events.txt`). I used core events of each rank's own process instead:
  - `l2_pf_miss_l2_l3`: L2 hardware prefetches that miss L3, i.e. go to DRAM;
  - `ls_any_fills_from_sys.mem_io_local`: L1 fills from local DRAM;
  - and their sum as the DRAM read estimate.

**Check against STREAM**
- Triad reads b and c and write-allocates a: 3 x 32 MiB per unit, 1724 units per 19.45 s step. That gives
  **286 GB/s of reads per node**, plus 95 GB/s of writes.
- The counter sum gives 347 GB/s (1.21x) and `l2_pf_miss_l2_l3` alone gives 233 GB/s (0.82x). So the counters
  bracket the true read traffic. Scaling the sum by 286/347 = 0.82 calibrates it to STREAM.

| kernel | DRAM reads, counter sum (GB/s per node) | calibrated to STREAM | total with writes (estimate) | % of peak (409.6 GB/s: 2 x 8 ch DDR4-3200) | IPC |
|---|---|---|---|---|---|
| STREAM triad | 347 | 286 (known) | 381 (known) | 93% | 0.81 |
| Halo (miniGhost 3D7PT, 100³ x 5 vars) | 190 | 157 | ~235 (reads x 1.5, one write per two reads incl. write-allocate) | ~57% (reads alone: 38%) | 1.85 |
| DGEMM (mt-dgemm N = 256) | 0.0 | 0 | ~0 | ~0% | 3.47 |

What this means:
- DGEMM's three 256 x 256 matrices (1.5 MiB per rank, 2 ranks per 32 MiB L3) stay in L3, so it does not touch DRAM.
- Halo uses about half the node's bandwidth.
- STREAM saturates the node's bandwidth.

`mbw_summary.csv` has the numbers. `n8/` holds the logs, bind.csv and the raw `perf stat` output of ranks 0
and 255 (the counts are scaled for multiplexing, 71% coverage).

## GPU busy % (`gpu_busy/`, from the existing 10-step runs; no new job)

**Method**
- In every GPU run the sampler records `nvidia-smi dmon` once a second (`sm` = percent of the interval in which a
  kernel ran) for all 4 GPUs per node.
- `gpu_busy.py` averages it over the whole run, over the compute windows and over the I/O windows of every step.
  The windows are each rank's `t_compute_start/end` and `t_step_end` from `ranks.csv`.
- At 0.5:1 and 0.1:1 the compute windows (0.5–1.6 s) are as short as the 1 s sampling interval. The compute and I/O
  split there is smeared, so only the run average is reliable.

| config | DM, mode | ratio | nodes | run | compute | I/O | steady step (s) |
|---|---|---|---|---|---|---|---|
| T2-0179 | HDF5 sync | 2:1 | 1 | 63% | 95% | 8% | 7.36 |
| T2-0180 | HDF5 async (shared) | 2:1 | 1 | 66% | 96% | 7% | 7.82 |
| T2-0181 | PDC sync | 2:1 | 1 | 74% | 92% | 24% | 5.89 |
| T2-0182 | PDC async (reserved) | 2:1 | 1 | 90% | 99% | – | 5.54 |
| T1-0088 | HDF5 sync | 2:1 | 8 | 64% | 93% | 3% | 9.40 |
| T1-0089 | HDF5 async | 2:1 | 8 | 70% | 96% | 4% | 9.50 |
| T1-0090 | PDC sync | 2:1 | 8 | 80% | 94% | 35% | 7.37 |
| T1-0091 | PDC async | 2:1 | 8 | 94% | 96% | 81% | 7.04 |
| T1-0092/93/94/95 | HDF5 sync / async, PDC sync / async | 0.5:1 | 8 | 30 / 30 / 47 / 70% | | | 3.77 / 4.46 / 2.00 / 1.67 |
| T1-0096/97/98/99 | same | 0.1:1 | 8 | 9 / 7 / 17 / 22% | | | 2.70 / 3.73 / 0.90 / 1.08 |

The GPU kernel keeps the GPU 92–99% busy while it runs. Over the whole run, the GPU is busy for the share of
the step that the I/O does not take:
- PDC async hides the reads and raises GPU busy from 80% (sync) to 94% at 2:1 on 8 nodes.
- HDF5 async barely changes it (64% → 70%), since its steps are no shorter.
