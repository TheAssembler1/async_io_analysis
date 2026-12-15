# Workload characterization: tuolumne GPU, 1 node(s), 4 ranks per node

| Workload | Should stress | Verdict | Evidence |
|---|---|---|---|
| gpu-block | GPU | FAIL | 25% of time in GPU kernels, 21.4 GB/s to and 21.5 GB/s from the device per rank |
