| label | cfg | sync run s | async run s | speedup run | steady sync s | steady async s | speedup steady | step1 async | last async | compute alone s | sync exposed I/O s (steady) | Halo (Fig 7) twin speedup run / steady |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| sleep weak N1 2:1 HDF5 shared | SLP-WK-0002-N1 | 209.1 | 150.0 | 1.39 | 20.84 | 13.95 | 1.49 | 15.59 | 22.80 | 13.66 | 7.19 | 0.93 / 0.94 |
| sleep weak N1 2:1 ADIOS2 shared | SLP-WK-0004-N1 | 167.9 | 143.2 | 1.17 | 16.79 | 14.04 | 1.20 | 13.91 | 16.98 | 13.66 | 3.14 | 0.95 / 0.95 |
| sleep weak N1 2:1 PDC reserved | SLP-WK-0006-N1 | 145.5 | 145.1 | 1.00 | 14.55 | 14.51 | 1.00 | 14.49 | 14.58 | 13.66 | 0.93 | 1.00 / 1.00 |
| sleep weak N2 2:1 HDF5 shared | SLP-WK-0002-N2 | 209.2 | 149.9 | 1.40 | 20.83 | 14.11 | 1.48 | 14.13 | 22.87 | 13.59 | 7.24 | 0.85 / 0.87 |
| sleep weak N2 2:1 ADIOS2 shared | SLP-WK-0004-N2 | 167.0 | 142.6 | 1.17 | 16.70 | 13.97 | 1.19 | 13.85 | 16.99 | 13.59 | 3.11 | 0.95 / 0.94 |
| sleep weak N2 2:1 PDC reserved | SLP-WK-0006-N2 | 144.9 | 144.6 | 1.00 | 14.49 | 14.46 | 1.00 | 14.45 | 14.51 | 13.59 | 0.95 | 1.00 / 1.00 |
| sleep weak N4 2:1 HDF5 shared | SLP-WK-0002-N4 | 204.7 | 151.2 | 1.35 | 20.33 | 13.97 | 1.46 | 15.33 | 24.12 | 13.26 | 7.07 | 0.85 / 0.86 |
| sleep weak N4 2:1 ADIOS2 shared | SLP-WK-0004-N4 | 164.0 | 139.4 | 1.18 | 16.39 | 13.66 | 1.20 | 13.54 | 16.61 | 13.27 | 3.13 | 0.93 / 0.93 |
| sleep weak N4 2:1 PDC reserved | SLP-WK-0006-N4 | 141.7 | 141.4 | 1.00 | 14.17 | 14.13 | 1.00 | 14.12 | 14.19 | 13.26 | 0.96 | 1.01 / 1.01 |
| sleep weak N16 2:1 HDF5 shared | SLP-WK-0002-N16 | 247.6 | 183.8 | 1.35 | 25.04 | 17.01 | 1.47 | 17.32 | 30.40 | 15.02 | 10.05 |  |
| sleep weak N16 2:1 ADIOS2 shared | SLP-WK-0004-N16 | 182.0 | 157.4 | 1.16 | 18.15 | 15.42 | 1.18 | 15.30 | 18.72 | 15.02 | 3.14 |  |
| sleep weak N16 2:1 PDC reserved | SLP-WK-0006-N16 | 159.3 | 159.2 | 1.00 | 15.93 | 15.92 | 1.00 | 15.89 | 15.94 | 15.02 | 0.97 |  |
