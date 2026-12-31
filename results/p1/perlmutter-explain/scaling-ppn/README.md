# Why ADIOS2 speedup rises and PDC speedup falls as ranks per node grow (16-node strong scaling)

Data: `../../perlmutter-10step/` (10-step runs). 16 nodes, VPIC-IO writes, 2:1, ranks per node 1-64. Strong
scaling: 128 GiB per step in total and 8 GiB per node at every point, so MiB per rank = 8192 / ppn. Writers per
node are fixed: HDF5 2 MPI-IO aggregators, ADIOS2 4 aggregators (TwoLevelShm), PDC 4 servers on reserved cores.
Labels: **MEASURED** = read off the CSVs or raw files. **INFERRED** = my reading of those numbers.

`scaling_ppn_table.csv` has one row per workload x DM x ppn. All values are means over steady steps 2-9:

| column | meaning |
|---|---|
| `writers_per_node`, `ranks_per_writer`, `gib_per_writer_per_step` | HDF5 min(ppn,2), ADIOS2 min(ppn,4), PDC 4 servers. 8 GiB per node / writers |
| `sync_compute_s`, `sync_io_s` | sync run: slowest-rank compute in the loop, and wall minus that compute (= visible I/O) |
| `raw_compute_alone_s` | summary's `raw_compute_s` (kernel measured alone). Kept for reference. It is wrong for Halo HDF5 ppn4 (see outliers) |
| `compute_to_sync_io`, `speedup_ceiling` | sync compute / sync I/O, and (C+IO)/max(C,IO) = the best overlap could give |
| `async_issue_s`, `async_wait_s` | steps CSV, each the **max over ranks**. They can come from different ranks, so issue + wait can exceed visible I/O |
| `async_visible_io_s` | async wall minus slowest-rank compute (summary `async_io_wait_steady_s`) |
| `compute_inflation_s` | async slowest-rank compute minus sync in-loop compute |
| `bg_cpu_compute_s` | CPU used by the process's other threads during the kernel, max over ranks |
| `adios_puts_copy_s`, `adios_begin_step_s` | ADIOS2 async: PerformPuts (copy into the BP5 buffer, main thread) and BeginStep (blocks until the previous background write is done) |
| `async_overhead_s` | async step minus sync compute. Async beats sync when this is below `sync_io_s` |

Steady speedup (sync/async). Ranks per node 1 / 2 / 4 / 8 / 16 / 32 / 64:

| | ADIOS2 | PDC | HDF5 |
|---|---|---|---|
| DGEMM | 0.945 0.949 0.964 0.973 0.997 0.993 1.002 | 1.200 1.030 1.019 0.951 0.993 1.004 0.991 | 0.93 0.91 0.94 0.91 0.94 0.88 0.89 |
| STREAM | 0.942 0.954 0.979 0.986 1.079 1.134 1.127 | 1.181 1.033 1.018 0.984 0.995 1.002 1.001 | 0.92 0.90 0.92 0.91 1.00 0.94 1.04 |
| Halo | 0.828 0.855 0.871 0.898 0.920 0.947 0.966 | 1.150 1.059 1.023 0.985 1.023 1.006 1.001 | 0.91 0.87 0.85 0.87 0.88 0.83 0.83 |

## ADIOS2: the per-rank copy shrinks, the aggregator's work does not

DGEMM numbers (s). STREAM and Halo follow the same pattern:

| ppn | sync I/O | async overhead | = inflation | + visible I/O | bg CPU (max rank) | puts copy |
|---|---|---|---|---|---|---|
| 1 | 13.05 | 15.53 | 9.42 | 6.10 | 8.79 | 6.09 |
| 2 | 6.54 | 7.99 | 4.87 | 3.13 | 4.26 | 3.12 |
| 4 | 3.53 | 4.42 | 2.81 | 1.56 | 2.32 | 1.55 |
| 8 | 3.65 | 4.27 | 3.21 | 1.06 | 2.69 | 0.80 |
| 16 | 3.41 | 3.48 | 2.83 | 0.64 | 2.67 | 0.39 |
| 32 | 3.12 | 3.24 | 2.86 | 0.39 | 2.62 | 0.24 |
| 64 | 2.95 | 2.92 | 2.69 | 0.23 | 2.59 | 0.14 |

1. **MEASURED: sync I/O follows the aggregator count.** It falls 13.0 → 6.5 → 3.5 s from ppn 1 to 4 (aggregators =
   min(ppn, 4)), then stays at 2.9-3.7 s. With 4 aggregators per node, extra ranks add no write bandwidth.
2. **MEASURED: background CPU sits on the aggregator ranks and depends on GiB per aggregator, not on ppn.** The
   max-rank `bg_cpu_s_compute` is 8.8 / 4.3 / 2.3 s at ppn 1 / 2 / 4 (8 / 4 / 2 GiB per aggregator). From ppn 4 up it
   stays at 2.6 s. In the per-rank files on Perlmutter (`ranks.csv`), all 64 ranks at ppn 4 (T2-0016) carry
   2.2-2.3 s, because every rank is an aggregator. At ppn 16 (T2-0028) and ppn 64 (T2-0034), the top ranks are
   multiples of 16 (0, 16, 48, 80, 224 …) at 2.6-2.7 s, and the median rank carries 0.72 / 0.39 s. The slowest
   compute rank is one of those aggregators (rank 48 or 208). The sync runs show 0 bg CPU.
3. **MEASURED: the main-thread copy is proportional to MiB per rank.** `adios_puts_s` = 6.09, 3.12, 1.55, 0.80,
   0.39, 0.24, 0.14 s, about 0.75 s per GiB. This copy is the visible I/O in the async step.
4. **INFERRED: why the speedup rises.** Async overhead = (aggregator core shared with its AsyncWrite thread, about
   2.7 s, flat for ppn ≥ 4) + (per-rank copy, shrinking 11x from ppn 4 to 64). Sync I/O stays flat. So the overhead
   falls toward the inflation term. For compute-bound DGEMM it reaches the sync I/O cost (overhead/sync I/O: 1.19 at
   ppn 1-4, 1.02 at ppn 16, 0.99 at ppn 64), so the speedup tops out at 1.0. The shared core has to do the same write
   work the sync write did. At ppn 1-2 there are fewer than 4 aggregators, so every term scales with 8 GiB/min(ppn,4)
   and the ratio stays at about 1.2.
5. **STREAM passes 1.0 (1.08-1.13 at ppn ≥ 16). MEASURED:** compute inflation falls to 0.6-0.9 s at ppn 16-64,
   even though the aggregators' bg CPU is 2.9-3.9 s. **INFERRED:** with 16-64 STREAM ranks saturating node memory
   bandwidth, losing core time on 4 aggregator ranks costs little. Those ranks stall on memory anyway, and they
   catch up when the other ranks' traffic stops. DGEMM is compute-bound and shows the full inflation.
6. **Halo stays lowest (0.83 → 0.97). MEASURED:** inflation is 16.7 s at ppn 1 and 3.5-5.6 s at ppn ≥ 4, about
   1-3 s more than DGEMM. At ppn 1 the main thread's CPU rises from 29.6 to 38.0 s. **INFERRED:** neighbour
   exchanges pass the aggregator's delay on to every rank, which spin in MPI while they wait. As the aggregators'
   share of ranks shrinks, the spread-out delay shrinks too.

## PDC: async hides only the server-side wait, and that wait disappears as clients multiply

DGEMM numbers (s):

| ppn | clients per server | sync I/O | async visible I/O | async issue (max) | async wait (max) | compute:sync I/O | ceiling |
|---|---|---|---|---|---|---|---|
| 1 | 0.25 | 28.78 | 18.90 | 18.55 | 4.51 | 1.05 | 1.95 |
| 2 | 0.5 | 5.29 | 4.70 | 4.74 | 0.97 | 4.0 | 1.25 |
| 4 | 1 | 2.55 | 2.29 | 2.84 | 0.71 | 8.0 | 1.13 |
| 8 | 2 | 1.47 | 1.35 | 1.46 | 0.59 | 13.4 | 1.07 |
| 16 | 4 | 1.08 | 1.02 | 1.59 | 1.06 | 19.5 | 1.05 |
| 32 | 8 | 0.92 | 0.87 | 1.39 | 0.98 | 16.6 | 1.06 |
| 64 | 16 | 0.85 | 0.81 | 1.64 | 0.78 | 18.6 | 1.05 |

1. **MEASURED: PDC costs the compute almost nothing.** Compute inflation is -0.7 to +0.5 s, with one exception
   (1.2 s for DGEMM at ppn 8), and client bg CPU is 0.1-0.2 s at every ppn (servers run on reserved cores). So
   speedup = (C + sync I/O) / (C + async visible I/O).
2. **MEASURED: sync I/O collapses as clients per node grow:** 28.8 → 5.3 → 2.6 → 1.5 → 0.9 s. At ppn 64 the step
   moves 8 GiB per node in 0.85 s, about 10 GB/s per node or 150 GB/s across 16 nodes. **INFERRED:** at ppn ≥ 4 the
   step covers only the client → server transfer, which is intra-node because the servers share the node. The
   servers write to Lustre later in the background, in both modes. Supporting evidence: `close_server`, the final
   flush, takes only 2-3 s at ppn ≥ 4.
3. **MEASURED: async removes only the wait.** At ppn 1 the async issue (`PDCregion_transfer_start_all`: copy into
   per-server buffers plus the transfer request, on the main thread) takes 18.5 s, and the async overhead is 19.6 s.
   Sync takes 28.8 s, with a 10.2 s wait. The 10 s saved is the server-side completion that sync waits for. At
   ppn ≥ 8, async visible I/O (0.8-1.35 s) is within 5-10% of sync I/O, so nothing is left to hide.
4. **MEASURED: the overlap ceiling collapses.** Compute is calibrated to 2x HDF5 sync I/O. PDC's sync I/O falls
   much faster than HDF5's (28.8 → 0.85 s against 18 → 8 s). So PDC's compute:I/O ratio goes 1.05 → 18.6, and its
   best possible speedup goes 1.95 → 1.05. The speedup falls mainly because there is less I/O to overlap, not
   because PDC gets worse. At ppn ≥ 16, PDC is within 5% of its ceiling.
5. **Server side. MEASURED** from the `threads.csv` sampler on Perlmutter: `pdc_server` CPU per node is 714 s over a
   716 s run at ppn 1 (about 1 core busy out of 4 servers), 718 s over 361 s at ppn 2 (about 2 cores), and 4 cores
   busy for the whole run at ppn ≥ 4 (1172/295, 1291/329, 1205/303, 1014/255 s at ppn 4/8/16/64). Each server
   always gets 2 GiB per step. **INFERRED:** at ppn 1-2 the 1-2 client threads per node, not the servers, limit the
   transfer. From ppn 4 up, the 4 servers are fully busy (or polling) and the per-step client transfer floors at
   about 0.8-1.5 s.
6. **Caveat (MEASURED): ppn 1 PDC is not steady.** Sync steps grow from 15 s to 35 s over the run (T2-0005) and async
   steps from 12 s to 26 s (T2-0006), with an 8 s sd. The 1.20 speedup therefore depends on run length. Node memory
   is not the cause: free memory stays above 400 GB and there are no dirty pages. The cause is not identified.

## HDF5 (for completeness): flat at about 0.9

**MEASURED:** the max-rank bg CPU is 13.5 s at ppn 1 and 8.5-11.6 s at ppn ≥ 2 (2 aggregators per node, 4 GiB
each). Compute inflation is 9-12 s, which is at or above sync I/O (8-11.6 s) at every ppn, so the speedup stays
below 1. The STREAM ppn 16/64 values of about 1.0 come from sync-baseline spikes; see `../outliers/` (row 1).

## Scripts

`scal.py` (per-step means of the steps CSVs), then `tab.py` (builds the table). They write a pickle to a scratch
path, so adjust the paths before rerunning. `rk.py` (per-rank `ranks.csv` breakdown) and `srv.py` (per-node thread
CPU from `threads.csv`) were run read-only on Perlmutter in `$PSCRATCH/aio_p1/s10/results`.
