# PDC server progress-loop test (Perlmutter, 2026-12-18)

STREAM + VPIC-IO, smoke sizes (32 MiB/rank, 32 ranks/node, 3 steps), CPU nodes. Not part of the published smoke
results, which use upstream's server loop.

- `tuned/`: all 10 PDC configs with `PDC_SERVER_PROGRESS_TIMEOUT_MS=0 PDC_SERVER_PROGRESS_SLEEP_US=1000`
- `ab_off/`, `ab_on/`: same build, variables unset (upstream: 200 ms, no sleep) / set, same jobs as `tuned/`
- PDC 1e42fbf + patches fdf9889f (`pdc-server-progress-knobs.patch`, `pdc-client-progress-timeout.patch`);
  client loop 0 ms / 1000 us. The setting was confirmed in every server log.

Seconds per step, mean of steps 2 and 3. "Published" is upstream's server loop. Server CPU: cores used per server
(4 servers per node). Rank delay: time all ranks together waited for a CPU during compute, whole run.

| config | compute published | tuned | visible I/O published | tuned | server CPU published | tuned | rank delay published | tuned |
|---|---|---|---|---|---|---|---|---|
| sync reserved N1 | 2.561 | 2.573 | 0.388 | 0.345 | 1.00 | 0.01 | 0.1 | 0.04 |
| sync reserved N2 | 2.803 | 2.798 | 0.441 | 0.390 | 1.00 | 0.01 | 0.1 | 0.11 |
| async reserved N1 | 2.574 | 2.559 | 0.346 | 0.388 | 1.00 | 0.03 | 0.0 | 0.03 |
| async reserved N2 | 2.807 | 2.797 | 0.418 | 0.392 | 1.00 | 0.03 | 0.0 | 0.05 |
| async server-node N1 | 2.561 | 2.584 | 0.309 | 0.334 | 1.00 | 0.02 | 1.5 | 1.7 |
| async server-node N2 | 2.804 | 2.805 | 0.499 | 0.501 | 1.00 | 0.04 | 2.0 | 2.8 |
| async shared N1 | 7.212 | 2.559 | 6.567 | 0.434 | 0.84 | 0.01 | 65 | 1.9 |
| async shared N2 | 8.453 | 2.805 | 7.573 | 0.501 | 0.86 | 0.02 | 154 | 4.4 |
| async smt N1 * | 7.776 | 2.563 | 7.266 | 0.430 | 0.85 | 0.02 | 72 | 2.1 |
| async smt N2 | 10.477 | 2.794 | 11.208 | 0.510 | 0.87 | 0.01 | 167 | 4.3 |

Compute measured alone was 10.5, 12.2, 11.5 and 16.5 s for shared N1, shared N2, smt N1 and smt N2 with upstream's
loop, and 2.55 to 2.80 s tuned.

Same-job comparison, visible I/O (s/step): the jobs hit their time limit, so most cases have one knobs-off sample.

| config | off | on |
|---|---|---|
| sync reserved N2 | 0.382 | 0.390, 0.418 * |
| async reserved N2 | 0.388 | 0.392 |
| async server-node N2 | 0.473 | 0.501, 0.500 |

\* The job was cut off while the servers shut down; the measured steps are complete.
