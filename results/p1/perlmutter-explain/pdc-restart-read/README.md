# Why are PDC restart reads faster with async than sync on Perlmutter?

## Question

On Perlmutter, PDC restart reads gain from async while HDF5 and ADIOS2 do not:

- EQSIM restart read: 1.23 (16 nodes, GPU) and 1.19 (32 nodes).
- Halo + restart read: 1.21, 1.14, 1.11, 1.09 and 1.08 at 1, 2, 4, 8 and 16 nodes (CPU).

These are steady-step speedups from `../../perlmutter-10step/p1_perlmutter_10step.compact.csv`.

The working assumption was that a restart read has little or nothing to overlap. Four causes were proposed:

- (a) async issues all regions at once, while sync issues them one by one;
- (b) the sync baseline pays server cache misses or idle-flush costs;
- (c) the server restarts differ between sync and async;
- (d) the step loops differ (prefetch, or re-opening objects every step).

Labels used below:

- **MEASURED**: read directly from the data or logs.
- **CODE**: read from the source.
- **INFERRED**: a reasoned explanation that no data here tests directly.

## Short answer

The assumption is wrong. Both workloads have compute to overlap, and that overlap is the whole gain:

- Halo: 5.9 s of stencil and halo exchange per step, against a 3.0 s read.
- EQSIM: about 1.9 s of mesh and material setup per restart, against a 2.0 s read.

The async read itself is not faster. Measured on the node's NIC, it moves data for the same time as the sync read or slightly longer. It finishes behind the compute.

All four proposed causes are ruled out:

- (a), (c) and (d) by the code;
- (b) and (c) by the server logs.

HDF5 and ADIOS2 show no gain for their own reasons (see "Why only PDC").

## Evidence

### 1. Where the time goes, per step (MEASURED)

`decomposition.csv` is produced by `decompose.py` from `runs/<cfg>.steps.csv`. Steady steps exclude the first and the last.

For Halo, the phases are wall-clock intervals taken from the step timestamps:

- pre-compute = `t_compute_start − t_step_start`;
- window = first compute start to last compute end.

**Halo + restart read, PDC (32 ranks/node, 256 MiB/rank, 10 steps)**

| nodes | sync pre-compute (= read) | sync compute | async pre-compute (issue) | async compute window | async wait | compute inflation | halo MPI time sync → async | step speedup |
|---|---|---|---|---|---|---|---|---|
| 1 | 3.04 | 5.87 | 0.11 | 7.20 | 0.055 | +1.33 | 0.73 → 1.96 | 1.21 |
| 2 | 3.03 | 5.89 | 0.11 | 7.68 | 0.055 | +1.79 | 0.93 → 2.63 | 1.14 |
| 4 | 3.02 | 5.96 | 0.11 | 7.95 | 0.055 | +1.99 | 1.18 → 3.13 | 1.11 |
| 8 | 3.01 | 6.08 | 0.11 | 8.21 | 0.056 | +2.13 | 1.36 → 3.44 | 1.09 |
| 16 | 2.99 | 5.95 | 0.11 | 8.12 | 0.056 | +2.17 | 1.47 → 3.59 | 1.08 |

All times are in seconds per step.

What this shows:

- Async takes about 2.9 s of read out of the critical path at every node count.
- The compute window grows by 1.3 to 2.2 s. Nearly all of that growth is halo MPI time; the stencil part rises only about 0.4 s.
- What remains is the gain, and it shrinks with node count.
- The first step behaves like the steady steps, with no first-step penalty: step-1 speedups are 1.21, 1.16, 1.12, 1.08 and 1.08 (compact.csv).

**EQSIM restart read, PDC (4 ranks/node, 1 GiB/rank, 10 restarts)**

| nodes | sync setup | sync read (issue + wait) | async setup | async issue | async wait | setup inflation | restart speedup |
|---|---|---|---|---|---|---|---|
| 1 | 1.85 | 1.98 (0.43 + 1.55) | 1.99 | 0.53 | 0.139 | +0.14 | 1.33 |
| 8 | 1.88 | 2.05 | 2.42 | 0.47 | 0.140 | +0.54 | 1.23 |
| 16 | 1.90 | 2.14 | 2.50 | 0.48 | 0.141 | +0.60 | 1.23 |
| 32 | 1.93 | 2.18 | 2.67 | 0.49 | 0.141 | +0.74 | 1.19 |

All times are in seconds per restart. The 32-node row comes from `../../perlmutter-32node/runs/T5-015[12]-N32.steps.csv`.

In both workloads, the sync read is about as long as the compute or setup it could overlap with, or shorter. That leaves room to overlap.

### 2. The async read is not faster: NIC receive bursts (MEASURED)

`nic_read_span.csv` is produced by `nic_read_span.py` from the sampler's `<cfg>.node<nid>.node.csv.gz`, which records `cxi_hni_sts_rx_ok_octets` every 100 ms. The files were copied read-only from `$PSCRATCH/aio_p1/{s10,s32}/results/`.

The servers' Lustre reads and the PDC bulk transfers both cross the NIC. Each read is therefore a clear burst: about 25 to 29 GiB per Halo step, and 12.4 GiB per EQSIM restart, on one node. In the table below, the Halo figure is the median per step (time from step start to the end of the burst). The EQSIM figure is the median per restart (length of the burst).

| workload | nodes | sync NIC burst | async NIC burst |
|---|---|---|---|
| Halo | 1 | 3.09 s | 3.76 s |
| Halo | 2 | 3.11 | 3.59 |
| Halo | 4 | 3.10 | 3.51 |
| Halo | 8 | 3.09 | 3.34 |
| Halo | 16 | 3.13 | 3.36 |
| EQSIM | 1 | 1.6 | 1.6 |
| EQSIM | 8 | 1.7 | 1.7 |
| EQSIM | 16 | 1.7 | 1.8 |
| EQSIM | 32 | 1.8 | 1.8 |

What this shows:

- The bytes moved are the same in both modes.
- The async read moves data for as long as the sync read or longer: Halo is 0.2 to 0.7 s longer, and EQSIM is within one 100 ms sample.
- In the sync Halo run, the server processes' `rchar` (per-process samples, `T5-0093`) shows the servers reading 8 GiB per step from about 0.6 s to 3.1 s after the step starts. The first ~0.6 s is object open and transfer setup.
- The async run's sampler did not capture the restarted servers' pids, so the NIC is the only async measure available.

### 3. (a) Issue pattern: identical in both modes (CODE)

Halo uses `src/io_pdc.c`:

- `batch_start` does the same thing in both modes: `PDCobj_open_coll`, then `PDCregion_transfer_create`, then one `PDCregion_transfer_start_all`.
- Sync then calls `batch_wait` (that is, `PDCregion_transfer_wait_all`) immediately.
- The restart pattern has one object and one region per rank per step (`restart_vars`, `src/aio_bench.c:81`). There is nothing to issue "one by one".

EQSIM uses `bench/apps/sw4/pdc/CheckPointPDC.C`:

- Both modes run the same `prefetch_restart_pdc()`: all fields' objects are opened, their transfers created, and then one `start_all` is issued.
- Async calls it early, from `setupRun` (`AIO_SW4_RESTART_PREFETCH=1`). Sync calls it from `read_checkpoint_pdc()`, immediately followed by `wait_all`.

A "sync read that issues all regions then waits" would therefore be the existing sync baseline. **Ruled out.**

### 4. (b) Cache misses and idle flush: absent in both modes (MEASURED)

The server logs are `$PSCRATCH/aio_p1/s10/results/<cfg>.pdc_server.log` and the s32 equivalents. I checked T5-0093/94, 0099/0100, 0105/06, 0111/12, 0111/12-N16, 0139/40, 0151/52-N16 and 0151/52-N32.

- Every timed read session starts from servers restarted with "loaded … 10 objects, 0 regions": the region cache is empty in both modes.
- In both modes there are 0 `Flushed N regions` (idle-flush) lines and 0 `Server flushed` lines after the restart.
- Idle flushes appear only while the staging write is being closed, which is untimed and identical in both modes (about 28.3 to 28.7 s staging close in both).
- In both modes, every read is a cache miss served from storage. The sync per-step read time is flat from step 0 to step 9 (3.02 to 3.07 s), with no pattern tied to the 3 s idle threshold.

**Ruled out.**

### 5. (c) Server restarts: identical (CODE + MEASURED)

- Halo (`bench/synthetic/run.sh`, `staged_input`): one `aio_pdc_restart` after staging, in both modes.
- EQSIM (`bench/apps/sw4/run.sh`, lines 129–139): `aio_pdc_restart` plus `aio_drop_cache` before each of the 10 restarts, in both modes.
- The logs confirm it: Halo shows 2 server sessions in both modes, and EQSIM shows 11 in both, with equal per-restart close times (about 0.33 s at 16 and 32 nodes).

**Ruled out.**

### 6. (d) Step loop: no prefetch and no extra opens (CODE)

`src/aio_bench.c:519–524`, `P_RESTART`:

- sync: issue s, wait, compute s;
- async: issue s, compute s, wait s.

Async does not prefetch s+1. That is the BD-CATS pattern, not restart. Both modes open and close the step's object every step: `PDCobj_open_coll` in `batch_start`, `PDCobj_close` in `batch_wait`.

EQSIM runs one read per application launch in both modes. **Ruled out.**

## Why only PDC gains: the read runs off the compute cores (INFERRED, from measured counters)

**PDC.** The reads are done by the PDC server processes, which run on reserved cores.

- During the sync read, the client's main thread spins: `main_cpu_s_io` is 2.99 s of 3.04 s.
- In async, the client spends 0.12 s of CPU on I/O.
- The compute therefore keeps its cores.

**HDF5 (shared-core placement).** The async compute rises by exactly the sync read time: +2.91 s against 2.88 s (Halo, 1 node), and +1.8 to 2.4 s against 2.6 to 3.0 s (EQSIM). The read moves into the compute phase instead of overlapping it: speedup 0.95 to 1.00.

**ADIOS2.** The async wait equals the sync read (0.96 s against 0.97 s, 1 node), so the read is not actually deferred.

The table in `decomposition.csv` covers all three data managers.

## Why the Halo gain shrinks with node count (INFERRED)

The hidden read stays at about 2.9 s per step. The compute inflation grows from 1.3 to 2.2 s, and about 95% of that growth is halo MPI time (+1.2 s at 1 node, +2.1 s at 16).

Two plausible contributors:

1. **NIC sharing.** The halo exchange shares the NIC with the read's traffic: 25 to 29 GiB/node/step over about 3.5 s. The static region partition spreads each region over all servers, including remote ones. The async read itself also stretches (section 2).
2. **Issue skew.** In async, the slowest rank spends 0.71 s in issue (`io_issue_s`), while the first rank starts computing after 0.11 s. Its neighbours wait for it in the halo exchange, which can account for up to ~0.6 s of the inflation.

The EQSIM setup inflation (+0.14 s growing to +0.74 s) likely has the same contention origin. None of this is separated by the existing data.

## Conclusion

| claim | label |
|---|---|
| The async gain is overlap of a 3.0 s (Halo) or 2.0 s (EQSIM) read with 5.9 s of compute or 1.9 s of setup. The premise "nothing to overlap" is wrong. | MEASURED |
| The async read is not faster than the sync read. It moves data for the same time, or 0.2–0.7 s longer (Halo). | MEASURED (NIC proxy, one node per config) |
| (a) one-by-one sync issue | ruled out: CODE (identical `start_all` + `wait_all`; Halo has 1 region per rank) |
| (b) cache miss or idle flush penalising sync | ruled out: MEASURED (empty cache in both, no idle flush during reads in either mode) |
| (c) different server restarts | ruled out: CODE + MEASURED |
| (d) prefetch or extra opens in one mode | ruled out: CODE |
| PDC gains where HDF5 and ADIOS2 do not because its reads run in server processes on reserved cores (HDF5's async read lands in the compute; ADIOS2's is not deferred) | INFERRED |
| The gain falls with nodes because halo MPI time grows under concurrent read traffic, plus issue skew | INFERRED; the split between the two is unknown |

Suggested wording for the paper: "PDC's restart read overlaps the compute (Halo) or the setup (EQSIM). The read itself is no faster, and its benefit shrinks with scale as the concurrent read traffic slows the halo exchange."

## Test that would settle the remainder

No test is needed for the original question. The data already shows that the gain is overlap, not a faster read.

One question stays open: how much of the Halo compute inflation is NIC contention and how much is issue skew. The smallest test that would separate them:

- Halo + restart read, PDC async, 1 node and 16 nodes, two variants:
  1. as run (baseline, already exists);
  2. with an `MPI_Barrier` after `read_issue` and before `COMPUTE`, which removes the skew.
- The barrier variant needs a one-line, env-gated change in `src/aio_bench.c`, so it requires approval: settings are frozen.
- Optionally add a no-kernel run (`--kernel none`) in sync and async, to time the read alone in both modes directly.
- Cost: each config is about 3 to 4 minutes (staging, ~30 s close, 10 steps of ~8 s). Four configs at 1 node plus two at 16 nodes come to about 0.3 node-hours at 1 node and about 2 node-hours at 16 nodes, so roughly 2.5 node-hours in total.

## Files

- `decompose.py` writes `decomposition.csv`: per-config steady-step decomposition, sync against async, for all restart-read configs and all data managers, from `../../perlmutter-{10step,32node}/runs/*.steps.csv`.
- `nic_read_span.py` writes `nic_read_span.csv`: NIC-burst read duration per step or restart.
  - It reads the sampler `node.csv.gz` and `steps.csv` from a local directory.
  - The raw sampler files are on Perlmutter under `$PSCRATCH/aio_p1/s10/results/` and `s32/results/`, and are not copied into the repo.
  - One node was analysed per config: nid007142 for 1-node Halo, nid004422 for 16-node Halo, nid002444 for 16-node EQSIM, and nid003273 for 32-node EQSIM. For the others, the first node listed.
