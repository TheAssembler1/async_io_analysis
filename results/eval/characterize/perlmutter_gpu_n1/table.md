# Workload characterization: perlmutter GPU, 1 node(s), 4 ranks per node

| Workload | Should stress | Verdict | Evidence |
|---|---|---|---|
| gpu-block | GPU | FAIL | 22% of time in GPU kernels, 10.1 GB/s to and 10.2 GB/s from the device per rank |
