# Changes to the Perlmutter smoke results

## 2026-12-18: async HDF5 rerun with the fixed async VOL

- Rerun: all 34 configs with `dm=hdf5`, `mode=async`, at 1 and 2 nodes (20 CPU, 14 GPU); all pass.
  - CPU: {dgemm,stream,halo}-vpic, stream-vpic smt and reserved, {dgemm,stream,halo}-bdcats, halo-restart, vpic-bdcats
  - GPU: gpu-explicit, cosmoflow, llama3ckpt, sw4-write, sw4-restart, warpx, nyx
- Library: vol-async v1.9 (4ca376c) with `src/scripts/vol-async-wait.patch` as of commit d75fabd. Against the
  earlier results the patch adds two use-after-free fixes: `H5VL_async_request_wait` (bd1a2a0) and
  `async_attr_write_fn` (d75fabd).
- Same sizes, steps and config IDs. The compute sizing of the earlier sync HDF5 runs was reused, so the sync
  results stay valid as baselines. Nothing else changed: every non-async-HDF5 row and file is as before.
- Reads were slower in this rerun: halo-restart compute per step 1.46 s (N1) and 1.88 s (N2), earlier 0.87 and
  0.98 s. This is not the library. Old and new library, alternated 4 times each in one job on the same nodes:

  | compute s/step (steps 2-3) | old library | new library |
  |---|---|---|
  | halo-restart N1 | 1.46, 0.87, 0.87, 0.88 | 0.92, 0.89, 0.87, 0.87 |
  | halo-restart N2 | 1.92, 0.94, 0.94, 0.95 | 1.00, 0.98, 0.95, 0.96 |

  The slow state also appeared with the old library (first pass of the job); its cause is not known. The published
  numbers are the rerun as measured, one sample per config: do not read a library effect into them.

## 2026-12-18: PDC rerun with the tuned client progress loop

- Rerun: all 50 configs with `dm=pdc` at 1 and 2 nodes; all pass. Synthetic write, read and mixed configs in
  reserved placement, stream-vpic async also in shared, smt and server-node; gpu-explicit, sw4-write, sw4-restart.
- Library: PDC 1e42fbf + patches f136aa20 (pin of `bench/deps/build_deps.sh` at c417311). New:
  `pdc-client-progress-timeout.patch`, client `HG_Progress` timeout 0 instead of 100 ms (sleep stays 1 ms), from the
  knob study. The servers' own loop is unchanged. The earlier CPU library also lacked
  `pdc-obj-create-uninitialized.patch`.
- Same sizes, steps and config IDs, compute sizing of the sync HDF5 runs. The server-node configs had been sized on
  their own before (N1 2.57 s, N2 3.11 s per step); they now use the same sizing as the other placements.
- Progress thread: CPU time during compute fell from about a full core per rank to under 2%.
- shared and smt are still slow. Each PDC server busy-polls at about 100% of a core that a rank also uses, so 4 of 32
  ranks per node are slowed and the others wait. Compute alone (no I/O) is slowed too, so `compute_slowdown` is
  misleading there: compare with the reserved or HDF5 sync compute time.
- Comparing with the earlier results: in 10 of them (marked *) the launcher had put servers and ranks on different
  nodes, because the job held a spare node. All rerun configs were checked and are placed as intended.

Seconds per step (mean; first step left out when there are 3 or more), one sample per config:

| config | compute old | new | visible I/O old | new |
|---|---|---|---|---|
| dgemm-bdcats-pdc-async-reserved-N1 | 0.552 | 0.549 | 0.198 | 0.101 |
| dgemm-bdcats-pdc-async-reserved-N2 | 2.341 | 2.340 | 0.235 | 0.173 |
| dgemm-bdcats-pdc-sync-reserved-N1 | 0.550 | 0.549 | 0.437 | 0.251 |
| dgemm-bdcats-pdc-sync-reserved-N2 | 2.343 | 2.329 | 0.464 | 0.280 |
| dgemm-vpic-pdc-async-reserved-N1 | 3.004 | 2.996 | 0.339 | 0.243 |
| dgemm-vpic-pdc-async-reserved-N2 | 3.164 | 3.171 | 0.491 | 0.266 |
| dgemm-vpic-pdc-sync-reserved-N1 * | 3.003 | 3.014 | 0.583 | 0.270 |
| dgemm-vpic-pdc-sync-reserved-N2 * | 3.172 | 3.171 | 0.737 | 1.138 |
| gpu-explicit-pdc-async-reserved-N1 | 0.524 | 0.523 | 0.131 | 0.083 |
| gpu-explicit-pdc-async-reserved-N2 | 0.595 | 0.596 | 0.086 | 0.042 |
| gpu-explicit-pdc-sync-reserved-N1 | 0.523 | 0.523 | 0.258 | 0.113 |
| gpu-explicit-pdc-sync-reserved-N2 | 0.595 | 0.595 | 0.286 | 0.079 |
| halo-bdcats-pdc-async-reserved-N1 | 0.630 | 0.634 | 0.182 | 0.096 |
| halo-bdcats-pdc-async-reserved-N2 | 0.560 | 0.564 | 0.193 | 0.107 |
| halo-bdcats-pdc-sync-reserved-N1 | 0.609 | 0.612 | 0.432 | 0.243 |
| halo-bdcats-pdc-sync-reserved-N2 | 0.534 | 0.529 | 0.437 | 0.268 |
| halo-restart-pdc-async-reserved-N1 | 0.695 | 0.695 | 0.194 | 0.105 |
| halo-restart-pdc-async-reserved-N2 | 0.793 | 0.798 | 0.196 | 0.108 |
| halo-restart-pdc-sync-reserved-N1 | 0.691 | 0.597 | 0.307 | 0.209 |
| halo-restart-pdc-sync-reserved-N2 | 0.777 | 0.677 | 0.308 | 0.217 |
| halo-vpic-pdc-async-reserved-N1 | 2.608 | 2.619 | 0.364 | 0.221 |
| halo-vpic-pdc-async-reserved-N2 | 2.663 | 2.668 | 0.399 | 0.223 |
| halo-vpic-pdc-sync-reserved-N1 * | 2.596 | 2.607 | 0.392 | 0.215 |
| halo-vpic-pdc-sync-reserved-N2 * | 2.647 | 2.650 | 0.414 | 0.216 |
| stream-bdcats-pdc-async-reserved-N1 | 0.586 | 0.587 | 0.267 | 0.167 |
| stream-bdcats-pdc-async-reserved-N2 | 1.915 | 1.915 | 0.480 | 0.307 |
| stream-bdcats-pdc-sync-reserved-N1 | 0.566 | 0.569 | 0.486 | 0.285 |
| stream-bdcats-pdc-sync-reserved-N2 | 1.892 | 1.900 | 0.589 | 0.431 |
| stream-vpic-pdc-async-reserved-N1 | 2.565 | 2.574 | 0.387 | 0.346 |
| stream-vpic-pdc-async-reserved-N2 * | 2.786 | 2.807 | 0.432 | 0.418 |
| stream-vpic-pdc-async-server-node-N1 | 3.245 | 2.561 | 1.393 | 0.309 |
| stream-vpic-pdc-async-server-node-N2 | 3.818 | 2.804 | 1.821 | 0.499 |
| stream-vpic-pdc-async-shared-N1 * | 3.154 | 7.212 | 1.510 | 6.567 |
| stream-vpic-pdc-async-shared-N2 | 19.015 | 8.453 | 18.256 | 7.573 |
| stream-vpic-pdc-async-smt-N1 | 16.687 | 7.776 | 16.233 | 7.266 |
| stream-vpic-pdc-async-smt-N2 * | 17.688 | 10.477 | 16.729 | 11.208 |
| stream-vpic-pdc-sync-reserved-N1 * | 2.564 | 2.561 | 0.479 | 0.388 |
| stream-vpic-pdc-sync-reserved-N2 * | 2.796 | 2.803 | 0.440 | 0.441 |
| sw4-restart-pdc-async-reserved-N1 | 0.511 | 0.479 | 0.219 | 0.219 |
| sw4-restart-pdc-async-reserved-N2 | 0.522 | 0.518 | 0.177 | 0.178 |
| sw4-restart-pdc-sync-reserved-N1 | 0.548 | 0.522 | 0.305 | 0.267 |
| sw4-restart-pdc-sync-reserved-N2 | 0.489 | 0.506 | 0.327 | 0.307 |
| sw4-write-pdc-async-reserved-N1 | 0.134 | 0.131 | 0.374 | 0.293 |
| sw4-write-pdc-async-reserved-N2 | 0.131 | 0.128 | 0.329 | 0.249 |
| sw4-write-pdc-sync-reserved-N1 * | 0.129 | 0.131 | 0.402 | 0.319 |
| sw4-write-pdc-sync-reserved-N2 | 0.134 | 0.133 | 0.414 | 0.266 |
| vpic-bdcats-pdc-async-reserved-N1 | 0.205 | 0.204 | 0.442 | 0.211 |
| vpic-bdcats-pdc-async-reserved-N2 | 0.205 | 0.205 | 0.443 | 0.221 |
| vpic-bdcats-pdc-sync-reserved-N1 | 0.246 | 0.160 | 0.521 | 0.246 |
| vpic-bdcats-pdc-sync-reserved-N2 | 0.258 | 0.153 | 0.492 | 0.244 |

## 2026-12-18: PDC shared and smt rerun with the per-placement progress-loop defaults

- Rerun: stream-vpic-pdc-async in shared and smt placement, N1 and N2 (4 configs); all pass. They replace the slow
  shared/smt results of the previous entry.
- The settings came from `bench/common/defaults.sh` (da6b9f5), nothing was set by hand: client 0 ms / 1000 us, server
  0 ms / 1000 us idle sleep, confirmed in every client and server log. PDC 1e42fbf + patches 50e225cd.
- Every other PDC config already matches the final settings (reserved and server-node: client 0 ms / 1000 us, upstream's
  server loop) and was not rerun.
- "Knob test" is the earlier run of the same setting in `server_knobs/tuned/`. Seconds per step, mean of steps 2 and 3:

| config | compute before | knob test | now | visible I/O before | knob test | now |
|---|---|---|---|---|---|---|
| shared N1 | 7.212 | 2.559 | 2.568 | 6.567 | 0.434 | 0.424 |
| shared N2 | 8.453 | 2.805 | 2.815 | 7.573 | 0.501 | 0.548 |
| smt N1 | 7.776 | 2.563 | 2.564 | 7.266 | 0.430 | 0.422 |
| smt N2 | 10.477 | 2.794 | 2.796 | 11.208 | 0.510 | 0.469 |

## Known gaps in all smoke rows (found Dec 19, fixed for the P1 runs)

- All `dm=pdc` rows: run before f4766df, so the PDC servers' final write to storage is not in any time. PDC's
  flush-all reply came before the data was written; PDC writes and reads return once the data is in server memory.
- Rows with reads (BD-CATS-IO, restart read, CosmoFlow, GPU kernel + DLIO, SW4 restart): run before the page cache
  was dropped ahead of timed reads (51fdc63, a4f0623), so reads may have come from memory.
