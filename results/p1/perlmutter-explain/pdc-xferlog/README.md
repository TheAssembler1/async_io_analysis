# PDC write hand-off log: when did the async transfer to the servers finish?

Follow-up to `../fig14-split/` ("When the background write actually finished"). The sampler shows when the PDC
servers write to Lustre, but not when a client's transfer to the servers completes: that goes through Mercury, not
write(). This adds a log of exactly that.

## What was added (`src/io_pdc.c`, off by default)

`AIO_PDC_XFER_LOG=<file>` turns it on. For each write step, every rank records CLOCK_REALTIME at four points:

- `issue_t`: write_issue entered, before the objects are created.
- `started_t`: `PDCregion_transfer_start_all` returned.
- `done_t`: `PDCregion_transfer_wait_all` returned, i.e. the transfer to the servers is complete.
- `joined_t`: the main thread's write_wait.

How each mode records `done_t`:

- Async: a waiter thread is started right after start_all. It calls wait_all and records `done_t` when it returns, usually during the next compute phase. write_wait then only joins the thread.
- Sync: `done_t` is the main thread's own wait_all.

The main thread makes no PDC call while the waiter runs. Every PDC call in the backend first joins the waiter (`xfer_join`), and the compute phase makes no PDC calls.

Rows are kept in a per-rank buffer and gathered to rank 0 at close, which writes one CSV with columns rank,step,mode,issue_t,started_t,done_t,joined_t. The times use the same clock as `steps.csv`. The binary was built separately in `$PSCRATCH/aio_p1/build-xferlog`: build-barrier plus this io_pdc.c and `-lpthread`.

## Test (job 63854039, debug queue, 1 node, about 0.5 node-h, all rc 0)

The setup is the Fig 14 weak 1-node point (T2-0077/0078): Halo + VPIC-IO, 2:1, 32 ppn, 256 MiB per rank, 10 steps, and 4 PDC servers per node. It uses the s10 calibration, the same binary for every config, and only the environment variable differs. The order was: sync on, async off, async on, sync off, async on, async off. Job script in `jobs/`, outputs in `runs/`.

`python3 xferlog.py runs` writes `xferlog.csv` (per config) and `xferlog_steps.csv` (per step). All values are steady-step means, steps 1–8.

| config | log | step s | compute s | halo MPI s | issue s | wait s | hand-off, last rank s | hand-off, mean rank s |
|---|---|---|---|---|---|---|---|---|
| XL-async-off-a | off | 15.359 | 14.502 | 2.346 | 0.851 | 0.606 | | |
| XL-async-on-a | on | 15.346 | 14.489 | 2.279 | 0.853 | 0.609 | 0.634 | 0.345 |
| XL-async-on-b | on | 15.349 | 14.491 | 2.390 | 0.854 | 0.609 | 0.631 | 0.348 |
| XL-async-off-b | off | 15.367 | 14.497 | 2.307 | 0.863 | 0.605 | | |
| XL-sync-on | on | 15.431 | 14.520 | 2.261 | 0.910 | 0.039 | 0.617 | 0.322 |
| XL-sync-off | off | 15.460 | 14.553 | 2.360 | 0.907 | 0.039 | | |

For comparison, the s10 originals had async compute 14.45 s and sync I/O 0.94 s.

Async "wait" is mostly the end-of-I/O MPI_Barrier, which is charged to wait. The waiter had already finished long before write_wait.

## Findings

**The logging has no measurable cost (MEASURED).** With logging on vs off:

- Async: step 15.35 vs 15.36 s, compute 14.49 vs 14.50 s.
- Sync: step 15.43 vs 15.46 s.

All differences are under 0.2%, and the two repeats differ from each other by as much. Halo MPI varies more, 2.28–2.39 s, but not with logging on or off.

**At 1 node, the async transfer to the servers finishes 0.1 s into the next compute phase (MEASURED).**

- Per rank, the transfer completes 0.07–0.64 s after start_all returns: 0.35 s on average, 0.63 s for the last rank. INFERRED: the spread fits each of the 4 servers serving its 8 ranks one after another.
- Measured from the first rank's issue, the last rank's transfer is done at 0.97 s. The async issue phase ends at 0.85 s, so the hand-off ends about 0.1 s after the next compute phase starts. That leaves about 14.4 s of compute still to run.
- In sync, the same hand-off takes 0.62 s for the last rank, and 0.91 s from first issue to last done. That is the sync I/O phase.

**What PDC async still costs at 1 node is on the main thread, in both modes (MEASURED).**

- Object create plus `start_all` takes 0.55 s on the mean rank and up to 0.86 s on the slowest rank, in both sync and async. This step copies each region into per-server buffers (PDC_REGION_STATIC) and sends the RPCs.
- Async only removes the wait, which is about 0.06 s of the 0.91 s. That explains why PDC sync and async steps differ by only 0.1 s at 1 node.

**Where the data really is:** the transfer to the servers is done within 1 s of issue. The servers then write it to Lustre about 11 s after issue (sampler, `../fig14-split/bg_write_span.csv`), during the next compute phase.

## Fig 14 PDC points with logging (not run; estimate)

Durations come from the s10/s32 runs of the same configs:

- Async, logging on, at the 12 points (weak 1–32 nodes and strong 16 nodes at 1–64 ppn): 16.2 node-h of run time. That is 2.1 for weak up to 16 nodes, 3.6 for 32 nodes and 10.5 for strong. About 18 node-h with job overhead.
- Adding sync with logging, for the start_all/wait split: another 16.7, about 37 node-h in total.
