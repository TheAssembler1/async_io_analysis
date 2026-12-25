# Halo 16-node, 4 ranks/node: reruns of the step-1 outliers (ppn4-a and ppn4-b)

Original runs (`../p1_perlmutter_10step.steps.csv`): step 1 of T2-0128 (HDF5 async) took 33.38 s and of T2-0129
(ADIOS2 sync) 32.59 s, far from their steady steps. Reruns, same configs and s10 calibration, 10 steps, m2621,
`$PSCRATCH/aio_p1/rep3/ppn4-{a,b}`:
- ppn4-a (63853227): T2-0127..0130, all rc 0. Export here.
- ppn4-b (63853252): T2-0127, T2-0128, both rc 0. Export in `../rep3-ppn4-b/`.

Step time (s, step end minus step start; steady = mean of steps 2-9):

| config | run | step 1 | steady | step 10 |
|---|---|---|---|---|
| T2-0127 HDF5 sync | original | 29.55 | 29.47 | 29.41 |
| | ppn4-a | 29.51 | 29.50 | 29.81 |
| | ppn4-b | 29.37 | 29.47 | 29.35 |
| T2-0128 HDF5 async | original | **33.38** | 34.78 | 44.90 |
| | ppn4-a | 22.50 | 34.50 | 47.65 |
| | ppn4-b | 20.90 | 34.85 | 44.85 |
| T2-0129 ADIOS2 sync | original | **32.59** | 23.41 | 23.44 |
| | ppn4-a | 23.51 | 23.28 | 23.29 |
| T2-0130 ADIOS2 async | original | 21.31 | 26.86 | 28.54 |
| | ppn4-a | 21.21 | 25.63 | 28.28 |

- MEASURED: the step-1 values did not recur in either rerun (T2-0128: 22.50 and 20.90 s; T2-0129: 23.51 s). Steady
  steps repeat within 0.4 s for T2-0127..0129; T2-0130 is 1.2 s lower in ppn4-a.
- Step 10 of HDF5 async includes the final drain (about 10-13 s), in every run.
- Per the repeat rule, the mean of all runs is the reported value (T2-0128 steady: 34.71 s, range 34.50-34.85).
