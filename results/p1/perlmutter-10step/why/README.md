# Why HDF5 sync writes slow down after 6 steps (10-step runs, Perlmutter)

Configs: HDF5 sync T1-0008-N8, T1-0014, T1-0070 (8 nodes, 256 MiB per rank), T2-0115, T2-0133 (16 nodes,
1 and 8 ranks per node); HDF5 async T1-0009-N8, T1-0002, T1-0059-N8, T1-0052; ADIOS2 sync T1-0010-N8, T2-0117.

- `raw/`: per-node sampler rows (`*.node.steps5-9.csv.gz`: page cache, dirty and writeback pages, NIC counters;
  `*.cpu.steps5-9.csv.gz`: per-CPU time) cut to steps 5-9, plus each config's `steps.csv` and `bind.csv`.
- `p1_perlmutter_10step.why_node.csv`, `.why_threads.csv`: CPU, thread and network samples per step and phase
  for these 11 configs (`bench/common/collect.py --why --why-per-step`).
- `stepio.py <results dir> <config>` prints, per step, the I/O window's page cache, dirty and writeback pages,
  free memory, NIC pause counts and bytes, as min-max over the nodes (run it in a directory with the full sampler files).

What the samples show (8 nodes, HDF5 sync, 8 GiB written per node per step):

| step | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|
| T1-0008-N8 write s | 7.4 | 6.6 | 6.6 | 6.5 | 6.5 | 6.4 | 8.4 | 8.5 | 8.6 | 8.6 |
| page cache per node, GB | 9 | 17 | 25 | 33 | 41 | 49 | 51 | 51 | 51 | 52 |

- The written data stays in each node's page cache as clean pages (dirty and writeback are 0: each step fsyncs).
  The cache grows by 8 GB per step until about 50 GB, on every node in the same step, and stays there. The write
  time rises by about 2 s (30 %) in exactly that step and stays up: the writers now have to evict old pages first.
  T1-0014 and T1-0070 show the same. Free memory is still about 400 GB, so this is a cap, not memory pressure.
- At 16 nodes and 1 rank per node (T2-0115, HDF5) the cache stops growing at about 33 GB, in step 4, and the
  write time rises from 14.6 s to 16-26 s. ADIOS2 at 16 nodes and 1 rank per node (T2-0117) slows by 1.7 s in step 5,
  when the cache reaches about 33 GB on some nodes.
- ADIOS2 at 8 nodes (T1-0010-N8) grows its cache to 83 GB with no cap and no slowdown, so the cap is not one
  fixed per-node limit. Likely a Lustre client limit on cached pages per file or per OST connection; the sampler
  could not read Lustre client statistics on the compute nodes (`sources.lustre: none`), so this is not confirmed.
- NIC bytes per step are the same in every step and pause counts show no pattern: the network is not the cause.
- HDF5 async (T1-0009-N8): the background write alternates between 2.1 and 0.7 s in steps 1-6 and takes 0.7-0.9 s
  after the cache stops growing; the step time is set by the compute there, so the cap barely shows.
