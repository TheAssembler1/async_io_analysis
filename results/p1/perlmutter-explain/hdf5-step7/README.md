# Why sync HDF5 writes slow down partway through a run (Perlmutter CPU)

**Question (explain item 1).** In sync HDF5 VPIC-IO runs on Perlmutter, the per-step write time jumps partway through
the run, at about the 6th or 7th write. Examples: 8-node DGEMM goes from 6.7 to 8.6 s, 16 nodes from 7.6 to 9.0-9.6 s,
and 1-node Halo from 6.5 to 7.4-7.6 s. ADIOS2 and PDC stay flat (MEASURED, `../../perlmutter-10step/runs/*.steps.csv`).
The hypothesis was that the page cache fills NUMA node 0, where both HDF5 writer (aggregator) ranks run.

**Test.** One node, job 63795678 (Dec 24 2026). It reruns T2-0073 (Halo + VPIC-IO, HDF5 sync, 32 ranks, 256 MiB/rank,
8 GiB written per step, 2 aggregators on ranks 0 and 1 = CPUs 0 and 4, NUMA node 0) for 14 steps instead of 10, in
four variants. Each variant samples `/sys/devices/system/node/node*/meminfo` (FilePages, MemFree, Dirty) every second
(`jobs/numa-n1.sbatch`):

- **a, default:** the paper setting.
- **b, stride16:** `MPICH_MPIIO_AGGREGATOR_PLACEMENT_STRIDE=16`, to move the second aggregator to rank 16 (NUMA 4).
- **c, interleave:** the whole program under `numactl --interleave=all` (`jobs/wrap_interleave.sh`).
- **d, evict:** a background loop that calls `posix_fadvise(DONTNEED)` on the output files every second (`jobs/evict.py`).

`analyze.py` writes `steps_numa.csv`: per step, the I/O time, the compute time, and NUMA node 0's page cache and free
memory at the end of the step's write.

## Result

Mean of steps 1-4 ("early") and steps 5-12 ("late"), in seconds per step and GiB:

| variant | I/O early | I/O late | compute | NUMA 0 free, early → late | page cache, all NUMA nodes, at the end |
|---|---|---|---|---|---|
| a default | 6.51 | **7.59 (+17%)** | 13.69 | 14.1 → **1.5** | 42 GiB, of which 39 on NUMA 0 |
| b stride16 | 6.32 | **7.48 (+18%)** | 13.66 | 14.1 → **1.5** | 42 GiB, of which 39 on NUMA 0 |
| c interleave | 6.69 | 6.67 (flat) | **19.58** | 54 → 48 | 113 GiB, spread over all 8 |
| d evict | 8.31 | 8.35 (flat) | 13.65 | 42.5 → 42.6 | 2-3 GiB |

Per step, default (I/O s): 6.4 6.8 6.3 6.3 6.7 | **7.6** 7.6 7.6 7.6 7.5 7.6 7.6 7.7 7.6. NUMA 0 free memory at the
end of steps 0-4: 43 → 27 → 18 → 10 → **1.8 GiB**. It then stays at 1.4-1.7 GiB.

## Findings

1. **MEASURED: the jump happens exactly when NUMA node 0 runs out of free memory.** The written data stays in the page
   cache of NUMA node 0 only, which is where the two writer ranks run: 39 of the 42 GiB of cached file pages. It
   grows by about 8 GiB per step until node 0's free memory reaches about 1.5 GiB, at the end of the 5th write. From
   the next write on, every write is 1.1 s (17%) slower, and it stays that way. The kernel does not spill the cache
   to the other seven NUMA nodes, which have about 400 GiB free. INFERRED: from then on, each write has to reclaim
   old cache pages on node 0 before it can allocate new ones, and the slowdown is that reclaim cost.
2. **MEASURED: spreading the page cache across all NUMA nodes removes the jump.** Under `numactl --interleave=all`,
   the cache spreads over all eight nodes, never runs low, and the write stays at 6.7 s for all 14 steps. But the
   interleave also slows the compute kernel by 43% (13.7 → 19.6 s), because its arrays are interleaved too. So this
   is a diagnostic, not a fix.
3. **MEASURED: keeping the cache small also removes the jump, but costs more than it saves.** Evicting the output
   files' pages every second keeps the cache at 2-3 GiB and the write flat. But every write is then 8.3 s, slower
   than even the late default writes. INFERRED: `DONTNEED` on dirty pages forces writeback early, and the eviction
   loop takes CPU time.
4. **Not tested: spreading the aggregators across NUMA nodes.** The stride setting did not move them. The MPICH
   aggregator display shows both aggregators still on ranks 0 and 1 (`AggPlacementStride=16 NumAggsRequested=2`, and
   the stride applies across nodes). So variant b repeats variant a, and confirms that the step and size of the jump
   reproduce (+1.16 s vs +1.08 s). A rank reorder or `cb_config_list` would be needed to test this.
5. **INFERRED, for the multi-node runs.** The same 8 GiB per node per step fills node 0 after 5-6 writes at any node
   count, which matches the jump at the 6th-7th write seen at 1-16 nodes. At 8-16 nodes the jump is larger (1.4-2 s)
   and some runs show a one-off stall of 7-17 s at the 7th write (`../outliers/README.md`). This is consistent with
   collective writes waiting for the slowest node's first reclaim, but this one-node test does not show a one-off
   stall, so the large spikes are only partly explained.

## For the paper

The steady-state sync HDF5 write includes a NUMA-local page-cache effect. Both MPI-IO aggregators sit on NUMA node 0,
and once that node's memory fills with cached output (after about 5 writes of 8 GiB per node), every later write pays
about 17% more for reclaim. The async runs write the same bytes from the same ranks. The sync steady mean (steps 2-9)
spans the transition, so it mixes pre-jump and post-jump steps. Reporting it separately, or as a caveat, is more
accurate than treating the slow steps as noise.

## Follow-up: aggregators on two NUMA nodes (jobs 63806634 and 63807323, Dec 24)

MPICH rank reorder (`MPICH_RANK_REORDER_METHOD=3`, order files in `jobs/`) moves MPI rank 1, the second aggregator,
from CPU 4 (NUMA 0) to another NUMA node. Binding follows the Slurm local ID, so the reorder changes which CPU rank 1
runs on. The MPICH display confirms that the custom order was used (aggregators are still ranks 0 and 1). The meminfo
samples confirm where rank 1 ran: the page cache now splits evenly between NUMA 0 and the target node. The small
`rankcpu` check failed to start (it was linked against a CUDA library), so placement is confirmed only through the
cache split. Same T2-0073 setup, 14 steps, plus a fresh default control in the same job (g).

| variant | 2nd aggregator on | I/O s, steps 2-9 | I/O s, steps 11-13 | jump at | compute | page cache when full |
|---|---|---|---|---|---|---|
| a default (first job) | NUMA 0 (CPU 4) | 7.13 | 7.65 | write 6 | 13.69 | 39 GiB on NUMA 0 |
| g default (control) | NUMA 0 (CPU 4) | 7.18 | 7.67 | write 6 | 13.6 | 40 GiB on NUMA 0 |
| h reorder, same socket | NUMA 1 (CPU 16) | 7.06 | 7.96 | write 12 | 13.7 | 46 + 44 GiB on NUMA 0 and 1 |
| f reorder, other socket | NUMA 4 (CPU 64) | 8.52 | 10.21 | write 12 | 13.7 | 48 + 46 GiB on NUMA 0 and 4 |

Per step: g 6.6 6.8 6.4 6.4 6.6 | 7.4 7.7 ... 7.7; h 7.4 7.4 7.1 7.1 7.0 7.1 7.0 7.0 7.1 7.1 7.1 | 7.6 8.1 8.2;
f 8.5 8.8 8.5 ... 8.6 | 9.5 10.4 10.7.

- **MEASURED: the jump follows page-cache capacity.** With the cache split over two NUMA nodes, there is twice the
  room, and the jump comes after about 11 writes instead of 5. It again starts when both nodes' free memory reaches
  about 1.5 GiB. Compute is unchanged (13.7 s).
- **MEASURED: spreading the aggregators is not a fix.** Every write before the jump is slower than the default's
  pre-jump writes: 7.0-7.4 s on the same socket (vs 6.3-6.8 s), and 8.4-8.8 s on the other socket. Over the paper's
  steady window (steps 2-9), the same-socket spread (7.06 s) equals the default (7.13-7.18 s). The cross-socket spread
  is 19% worse. The jump, when it comes, is as large or larger (+0.9 and +1.7 s).
- INFERRED: the aggregators placed apart pay more for collective-buffering traffic, especially across sockets (the
  other socket's memory and possibly the NIC path). Not measured further.

**Conclusion for item 1:** the sync HDF5 slowdown partway through a run is the writer NUMA node's page cache filling
(MEASURED in four ways: default, interleave, eviction, split across two nodes). The obvious placement changes trade it
for slower writes or slower compute. So the paper should describe the effect and split or caveat the sync steady mean,
rather than change the setup.
