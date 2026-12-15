# Workload characterization: perlmutter GPU, 1 node(s), 4 ranks per node

| Workload | Should stress | Verdict | Evidence |
|---|---|---|---|
| gpu-block | GPU | pass | 87% of time in GPU kernels, 1.3 GB/s to and 1.3 GB/s from the device per rank |
