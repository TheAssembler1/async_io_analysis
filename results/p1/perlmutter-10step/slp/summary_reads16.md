| label | cfg | sync run s | async run s | speedup run | steady sync s | steady async s | speedup steady | step1 async | last async | compute alone s | sync exposed I/O s (steady) | DGEMM twin speedup run / steady |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| sleep reads N16 P1 2:1 HDF5 shared | SLP-RD-P1-0002-N16 | 267.6 | 184.3 | 1.45 | 26.92 | 17.25 | 1.56 | 28.97 | 17.38 | 17.23 | 9.71 | 1.01 / 1.04 |
| sleep reads N16 P1 2:1 PDC reserved | SLP-RD-P1-0004-N16 | 573.1 | 319.6 | 1.79 | 57.85 | 31.58 | 1.83 | 47.66 | 19.26 | 17.23 | 63.79 | 1.61 / 1.66 |
| sleep reads N16 P2 2:1 HDF5 shared | SLP-RD-P2-0002-N16 | 243.6 | 177.9 | 1.37 | 24.36 | 16.97 | 1.44 | 25.11 | 17.00 | 16.97 | 7.39 | 1.04 / 1.06 |
| sleep reads N16 P2 2:1 PDC reserved | SLP-RD-P2-0004-N16 | 331.5 | 209.4 | 1.58 | 33.29 | 20.21 | 1.65 | 30.19 | 17.48 | 16.97 | 25.73 | 1.33 / 1.37 |
| sleep reads N16 P4 2:1 HDF5 shared | SLP-RD-P4-0002-N16 | 163.0 | 116.0 | 1.41 | 16.28 | 10.95 | 1.49 | 17.33 | 10.99 | 10.95 | 5.33 | 1.03 / 1.04 |
| sleep reads N16 P4 2:1 PDC reserved | SLP-RD-P4-0004-N16 | 149.5 | 124.5 | 1.20 | 14.95 | 12.16 | 1.23 | 16.13 | 11.08 | 10.95 | 4.68 | 1.16 / 1.18 |
| sleep reads N16 P8 2:1 HDF5 shared | SLP-RD-P8-0002-N16 | 116.6 | 82.6 | 1.41 | 11.67 | 7.76 | 1.50 | 12.66 | 7.82 | 7.76 | 3.91 | 1.01 / 1.02 |
| sleep reads N16 P8 2:1 PDC reserved | SLP-RD-P8-0004-N16 | 112.1 | 89.5 | 1.25 | 11.19 | 8.69 | 1.29 | 12.08 | 7.83 | 7.76 | 3.81 | 1.14 / 1.16 |
| sleep reads N16 P16 2:1 HDF5 shared | SLP-RD-P16-0002-N16 | 106.4 | 89.1 | 1.19 | 10.63 | 7.08 | 1.50 | 25.29 | 7.15 | 7.08 | 3.55 | 1.00 / 1.02 |
| sleep reads N16 P16 2:1 PDC reserved | SLP-RD-P16-0004-N16 | 103.1 | 81.6 | 1.26 | 10.31 | 7.92 | 1.30 | 11.09 | 7.16 | 7.08 | 3.43 | 1.19 / 1.22 |
| sleep reads N16 P32 2:1 HDF5 shared | SLP-RD-P32-0002-N16 | 94.9 | 68.0 | 1.40 | 9.48 | 6.33 | 1.50 | 10.99 | 6.39 | 6.33 | 3.16 | 1.00 / 1.02 |
| sleep reads N16 P32 2:1 PDC reserved | SLP-RD-P32-0004-N16 | 95.7 | 74.1 | 1.29 | 9.57 | 7.17 | 1.34 | 10.33 | 6.40 | 6.33 | 3.42 | 1.25 / 1.28 |
| sleep reads N16 P64 2:1 HDF5 shared | SLP-RD-P64-0002-N16 | 93.9 | 67.4 | 1.39 | 9.38 | 6.28 | 1.49 | 10.84 | 6.34 | 6.28 | 3.10 | 1.00 / 1.02 |
| sleep reads N16 P64 2:1 PDC reserved | SLP-RD-P64-0004-N16 | 97.5 | 74.0 | 1.32 | 9.74 | 7.13 | 1.37 | 10.54 | 6.43 | 6.28 | 3.67 | 1.21 / 1.25 |
