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
