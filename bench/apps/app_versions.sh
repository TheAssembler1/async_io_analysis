# Application pins for bench/apps/{warpx,nyx} (sourced after bench/deps/versions.sh).
# CONFIRM: merge into bench/deps/versions.sh (DESIGN.md: pins live in one place).
# Tags verified with `git ls-remote` on 2026-12-18.

# WarpX 26.12 (tag -> a95aa20); its dependencies.json pins AMReX 26.12 (-> db5d6cd) and
# requires openPMD-api >= 0.17.0 (cmake/dependencies/openPMD.cmake, internal default 0.17.1).
WARPX_REPO=https://github.com/BLAST-WarpX/warpx.git
WARPX_VERSION=${WARPX_VERSION:-26.12}
WARPX_AMREX_BRANCH=${WARPX_AMREX_BRANCH:-26.12}

# openPMD-api 0.17.1 (tag -> f0033b4), built by bench/apps/warpx/build.sh against $AIO_PREFIX
# HDF5 + ADIOS2 with bench/apps/warpx/patches/openpmd-api-0.17.1-hdf5-async.patch.
OPENPMD_REPO=https://github.com/openPMD/openPMD-api.git
OPENPMD_VERSION=${OPENPMD_VERSION:-0.17.1}
# openPMD-api 0.17.1's own pins (cmake/dependencies/{json,toml11}.cmake), cloned with git
NLOHMANN_JSON_REPO=https://github.com/nlohmann/json.git
NLOHMANN_JSON_TAG=v3.12.0
TOML11_REPO=https://github.com/ToruNiina/toml11.git
TOML11_COMMIT=b32a2fff0d27e1f7522f26a125101500ddb47156

# Nyx 26.09 (tag -> e06eabc); its subprojects/amrex submodule pins AMReX 6e875b7 (2026-08-12),
# which bench/apps/nyx/patches/amrex-hdf5-aio-timing.patch targets.
NYX_REPO=https://github.com/AMReX-Astro/Nyx.git
NYX_VERSION=${NYX_VERSION:-26.09}
NYX_AMREX_COMMIT=6e875b7cc1a4eec78e22ae4cdaa79f88acf5169e
