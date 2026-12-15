# Evaluation harness

## Step 1: check that each workload stresses the right resource

On a login node of each machine:

    git clone -b claude/project-thread-y2f2tn https://github.com/TheAssembler1/async_io_analysis.git
    cd async_io_analysis
    ./run_characterization.sh perlmutter      # on Perlmutter
    ./run_characterization.sh tuolumne        # on Tuolumne

The script builds everything into scratch (`$PSCRATCH/aio_eval`, or
`/p/lustre5/$USER/aio_eval`), then submits three jobs of at most 30 minutes:
1 node, 16 nodes, and 1 GPU node. When they have finished, send the results back:

    git add results/eval/characterize
    git commit -m "Characterization results from <machine>"
    git push

To read them yourself: `results/eval/characterize/<machine>_n<nodes>/table.md`
has a verdict per workload. `characterization.tex` in the same directory is the
table for the paper, with every machine measured so far;
`./run_characterization.sh table` rebuilds it after pulling the other machine's results.

Settings, as environment variables in front of the command:

| variable | default | |
|---|---|---|
| `NODES` | `"1 16"` | node counts, one job each |
| `ACCOUNT` | `m2621` on Perlmutter, your default bank on Tuolumne | |
| `QOS` / `QUEUE` | Perlmutter: debug up to 8 nodes, else regular. Tuolumne: pdebug | |
| `GPU=0`, `READS=0` | on | leave out the GPU job or the read workloads |
| `READS=only` | | only repeat the read workloads (and the GPU job), keep the kernel results |
| `SKIP_BUILD=1` | | submit again without building |

The PDC build fetches its patches from the private `tuolumne_benchmark`
repository. Give it a GitHub token that can read that repository:

    read -rs GITHUB_TOKEN && export GITHUB_TOKEN     # paste the token, press Enter
    ./run_characterization.sh perlmutter

An SSH key on GitHub, or a copy of the patches named by `PDC_PATCHES=<dir>`,
works too. Without any of them the script says so and submits the kernels
without the reads.

A build that fails prints the end of its log. Run the script again after fixing
it: finished components are not rebuilt. If only the I/O stack or the GPU kernel
fails to build, the CPU kernels are still submitted.

### What is measured

Each kernel runs alone, with no I/O, on 32 ranks per node (4 on GPU nodes), one
rank per core (`src/kprofile.c`).

| workload | passes if |
|---|---|
| dgemm | at least 8 FLOP/cycle, under 10% of peak memory bandwidth, under 15% slower when all ranks run |
| STREAM | 75% or more of the peak bandwidth measured on the same node |
| halo, allreduce | 90% or more of the time in MPI. One node cannot show the network, hence the 16-node job |
| GPU kernel | 80% or more of the time in GPU kernels |
| reads (HDF5, ADIOS2, PDC) | 90% or more of the time in reads, nothing left in the nodes' page cache beforehand, contents verified |

FLOPs and memory traffic come from hardware counters (`perf_event_open`) where
the machine allows them. Where it does not, FLOP/cycle comes from the known
operation count and a measured clock, and the memory column stays empty for
everything but STREAM. NIC traffic comes from the Slingshot counters in `/sys`.

Kernel sizes can be changed without rebuilding: `AIO_GEMM_N` (128),
`AIO_STREAM_MB` (32, per array), `AIO_HALO_KB` (512, per face), `AIO_RED_BYTES`
(8), `AIO_GPU_XFER_MB` (2 here, each way per unit of work). The 1-node job also
sweeps them.

## Step 2: the synthetic runs

Uses the build from step 1. `DRY=1` prints the submissions without sending them.

    ./run_p1.sh perlmutter                  # everything for that machine
    ./run_p1.sh perlmutter halo:4 vpic:16   # or only these workload:nodes
    ./run_p1.sh table                       # time breakdown of what has been measured

A job runs one workload at one node count: for each data manager an I/O-only
run, which sets the compute length, then compute with blocking I/O, then the same
work with asynchronous I/O in each placement (`placement.py`). Submitting it
again continues after the last finished run. Every run records where its threads
were halfway through, and fails if that is not what the placement says.

Try it small first: `ARGS="--steps 3 --mb 16 --out /tmp/p1" ./run_p1.sh perlmutter halo:1`.

| workload | compute | I/O |
|---|---|---|
| dgemm, stream, halo, allreduce | that kernel | one array per step, written |
| vpic | spin (one core, no memory or network) | the eight VPIC-IO particle variables, written |
| bdcats | spin | the same file, read |
| restart | halo | the halo run's output, read |

`breakdown.py` splits the time of each run into base compute, compute inflation,
base I/O and I/O inflation; its header has the definitions.

## Files

    build.sh, env.sh, machines/   pinned software stack, the same versions on every machine
    characterize.py               runs and judges the workloads
    paper_table.py                LaTeX table over all machines
    run_p1.py                     one workload at one node count
    placement.py, pin_server.sh   CPUs for ranks, background threads and PDC servers
    breakdown.py                  where the time of each run went
    launch.py                     srun / flux / mpirun command lines, CPU maps, PDC servers
    job.sh                        batch script used by both schedulers
    patches/                      a Mercury header that PDC still includes
