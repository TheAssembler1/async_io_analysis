# PDC Halo restart read: issue skew vs contention (barrier test)

Follow-up to `../README.md` ("Still open"). With async PDC, the Halo compute grows by 1.3 s at 1 node and 2.2 s at
16 nodes. Two candidate causes: issue skew, where fast ranks start computing and then wait in the first halo exchange
for ranks that are still issuing, and contention from the servers moving the read data during compute.
`AIO_ISSUE_BARRIER=1` (new, off by default, commit c13d8c72) adds an `MPI_Barrier` after the read issue, charged to
issue, so compute can no longer absorb the skew. Same configs as T5-0093/0094 (1 node) and T5-0112-N16 (16 nodes),
binary from the same source plus the barrier (`$PSCRATCH/aio_p1/build-barrier`; it includes `halo_allreduce_s`).
Jobs 63796082 (1 node: sync, async, async+barrier, sync+barrier) and 63796083 (16 nodes: async, async+barrier).
All rc 0. `analyze.py` writes `barrier.csv` (steady steps 2-9; halo columns are the max over ranks).

| run | compute | face exchange (MPI − Allreduce) | Allreduce | stencil | step |
|---|---|---|---|---|---|
| 1 node sync | 5.88 | 0.13 | 0.60 | 5.36 | 8.93 |
| 1 node sync + barrier | 5.79 | 0.10 | 0.55 | 5.38 | 8.90 |
| 1 node async | 7.18 | 0.43 | 1.43 | 5.77 | 7.35 |
| 1 node async + barrier | 6.59 | 0.11 | 1.32 | 5.78 | 7.34 |
| 16 nodes sync (T5-0111-N16, original run) | 5.95 | MPI 1.47 in all (no Allreduce split in that binary) | | | 8.94 |
| 16 nodes async (original T5-0112-N16: 8.12) | 8.27 | 0.64 | 3.12 | 4.89 | 8.47 |
| 16 nodes async + barrier | 7.56 | 0.14 | 2.98 | 4.89 | 8.40 |

## Findings

- **MEASURED: issue skew is 45% of the compute growth at 1 node and 30% at 16 nodes.** The barrier removes 0.59 of
  1.30 s at 1 node and 0.70 of 2.32 s at 16 nodes. All of it was face-exchange waiting: face exchange drops to 0.11 s
  at 1 node (sync: 0.10-0.13) and 0.14 s at 16 nodes.
- **MEASURED: removing the skew does not shorten the step** (7.35 → 7.34 s at 1 node, 8.47 → 8.40 s at 16 nodes). The
  time moves from compute to issue.
- **MEASURED: the rest (0.71 s at 1 node, 1.61 s at 16 nodes) is in the Allreduce and the slowest rank's stencil.**
  At 1 node the Allreduce is 0.7 s longer than in sync, and the slowest rank's stencil 0.4 s longer. At 16 nodes the
  Allreduce is 3.0 s even with the barrier. INFERRED: while the servers deliver the read into client memory, some
  ranks' stencil runs slower (memory or NIC contention on that node), and every rank waits for them at the next
  Allreduce. This part grows with node count, because the slowest of more ranks sets the pace. This is the part of
  the PDC gain that shrinks with scale.
- Halo faces themselves are not slowed (face exchange back at the sync value with the barrier), so this is not
  network contention on the halo messages.

## Caveat

One run per setting. The 16-node async control (8.27 s compute) is 2% above the original T5-0112-N16 (8.12 s). The
16-node sync reference is the original run, which has no Allreduce split.
