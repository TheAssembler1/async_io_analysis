# Workload characterization: tuolumne GPU, 1 node(s), 4 ranks per node

| Workload | Should stress | Verdict | Evidence |
|---|---|---|---|
| gpu-block | GPU | pass | 90% of time in GPU kernels, 2.4 GB/s to and 2.5 GB/s from the device per rank |
