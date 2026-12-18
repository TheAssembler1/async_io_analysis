# PDC client progress-loop settings on reserved cores (Perlmutter, 2026-12-18)

Reserved placement, 2 CPU nodes, smoke sizes (2 GiB per step, 3 steps), one job, settings interleaved, two repeats.
Client setting = `PDC_CLIENT_PROGRESS_TIMEOUT_MS` / `PDC_CLIENT_PROGRESS_SLEEP_US`, confirmed in every client log.
PDC servers on upstream's loop, except `srvtuned` (server 0 ms / 1000 us). PDC 1e42fbf + patches 50e225cd.

- `<setting>-r<repeat>/`: results of each run; `summary.csv`: the numbers below
- `bulk_transfers.csv.gz`: start and end of every bulk transfer on the servers (`bench/common/pdc_bulk_trace.c`)

Values are repeat 1, repeat 2. Visible I/O = issue + wait, mean of steps 2 and 3. Visible throughput = bytes per step /
visible I/O. Data movement = bytes / (first transfer start to last transfer end on the servers), mean over the bursts.
Wait includes `PDCregion_transfer_close`, which joins the progress thread; the join is not timed on its own.

| config | client setting | visible throughput GiB/s | visible I/O s | wait s | data movement GiB/s | compute s |
|---|---|---|---|---|---|---|
| stream-vpic sync | **0 / 1000** | **4.66, 5.06** | 0.429, 0.395 | 0.063, 0.063 | 16.2, 16.5 | 2.80, 2.80 |
| | 0 / 0 | 4.38, 4.20 | 0.457, 0.476 | 0.111, 0.098 | 18.1, 18.1 | 2.79, 2.80 |
| | 100 / 0 | 3.54, 3.22 | 0.564, 0.621 | 0.083, 0.193 | 18.1, 16.3 | 2.80, 2.80 |
| | 100 / 1000 (upstream) | 3.86, 3.85 | 0.519, 0.520 | 0.146, 0.157 | 18.0, 16.6 | 2.79, 2.80 |
| stream-vpic async | **0 / 1000** | **5.59, 4.38** | 0.358, 0.456 | 0.110, 0.104 | 14.3, 14.8 | 2.80, 2.82 |
| | 0 / 0 | 3.33, 3.55 | 0.601, 0.563 | 0.284, 0.260 | 12.4, 14.3 | 2.81, 2.80 |
| | 100 / 0 | 3.10, 3.05 | 0.645, 0.656 | 0.305, 0.320 | 14.5, 15.0 | 2.80, 2.80 |
| | 100 / 1000 (upstream) | 3.50, 3.50 | 0.572, 0.571 | 0.209, 0.189 | 13.7, 14.1 | 2.80, 2.81 |
| | 0 / 1000, server tuned | 5.05, 5.12 | 0.396, 0.391 | 0.127, 0.109 | 13.3, 14.5 | 2.81, 2.81 |
| stream-bdcats async | **0 / 1000** | **6.89, 5.95** | 0.290, 0.336 | 0.200, 0.223 | 9.3, 9.4 | 1.91, 1.91 |
| | 0 / 0 | 4.59, 4.78 | 0.436, 0.418 | 0.304, 0.312 | 8.2, 8.5 | 1.91, 1.91 |
| | 100 / 0 | 3.78, 3.46 | 0.529, 0.579 | 0.417, 0.432 | 7.9, 8.1 | 1.90, 1.91 |
| | 100 / 1000 (upstream) | 4.65, 4.70 | 0.430, 0.426 | 0.307, 0.304 | 8.3, 7.9 | 1.91, 1.91 |

- 0 / 1000 has the highest visible throughput in every config, by more than the spread of the repeats.
- The servers move the data, in 0.11 to 0.16 s per step for writes, with any client setting. Only in sync writes did
  0 / 1000 move it about 0.01 s slower than the best setting; its visible I/O was still the lowest.
- With this client setting, the busy and the tuned server loop cannot be told apart.
