# SW4 application pins (sourced by bench/apps/sw4/build.sh after bench/deps/versions.sh).
# CONFIRM: merge into bench/deps/versions.sh (DESIGN.md: pins live in one place).
# Verified with `git ls-remote` / clone on 2026-12-18.

# SW4 GPU code lives on the `raja` branch of geodynamics/sw4 (master = v3.0 CPU code, last
# changed 2023-12). raja head 2026-11-18 (PR #257 "raja-velocity-restart"). It has the RAJA
# CUDA/HIP Make configs (configs/make.raja.perlmutter.gcc, configs/make.rzadams = MI300A gfx942)
# and the HDF5 async code path (-DUSE_HDF5_ASYNC: CheckPoint.C, ESSI3DHDF5.C, main.C).
# Alternative (not used): branch unified-backends 850ab91 (CMake SW4_BACKEND=CUDA|HIP, CUDA
# validated on Perlmutter 2026-10, HIP "remains to be tested"), same CheckPoint.C async code.
SW4_REPO=https://github.com/geodynamics/sw4.git
SW4_BRANCH=raja
SW4_COMMIT=${SW4_COMMIT:-e3a889a3d96cb43194e7d10d55b6e7381a464e20}

# RAJA / Umpire: the versions of the 2026-10 Perlmutter validation of the raja branch
# (doc/unified-backends-validation.md on unified-backends: RAJA 2026.07.0, Umpire 2026.07.1,
# CUDA 13.2, GNU 13.2.1, Cray MPICH 9.1). RAJA v2026.07.0 -> 80d218e, Umpire v2026.07.1 -> 5639f6c.
RAJA_REPO=https://github.com/LLNL/RAJA.git
RAJA_TAG=${RAJA_TAG:-v2026.07.0}
UMPIRE_REPO=https://github.com/LLNL/Umpire.git
UMPIRE_TAG=${UMPIRE_TAG:-v2026.07.1}

# PROJ is only needed for geographic coordinates (lat/lon, rfile/sfile/GMG models); the
# LOH.1 benchmark deck uses Cartesian coordinates only, so SW4 is built with proj=no.
# Set SW4_WITH_PROJ=1 to build PROJ 9.x and link it. PROJ 9.7.1 (latest 9.x tags: 9.8.1, 9.9.x).
PROJ_REPO=https://github.com/OSGeo/PROJ.git
PROJ_TAG=${PROJ_TAG:-9.7.1}
