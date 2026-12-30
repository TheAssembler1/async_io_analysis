#!/usr/bin/env bash
# Build the GPU kernel + DLIO driver (bench/gpu/gpu_dlio) for one machine.
#   AIO_MACHINE=perlmutter|tuolumne|local [AIO_PREFIX=...] bench/gpu/build.sh
# Env:
#   AIO_GPU_RUNTIME  cuda|hip|none   (machine profile: perlmutter gpu -> cuda, tuolumne -> hip,
#                                     local -> none = CPU fallback src/gpu_stub.c)
#   AIO_GPU_ARCH     sm_80 | gfx942  (machine profile)
#   AIO_GPU_PDC      auto|0|1        link PDC (auto: if $AIO_PREFIX/include/pdc.h exists)
#   AIO_GPU_BUILD    output dir      (default $AIO_ROOT/bench/gpu/build/$AIO_MACHINE)
# Perlmutter: AIO_NODE_TYPE=gpu is forced (cudatoolkit + craype-accel-nvidia80 via the profile);
#   C with the Cray wrapper `cc`, CUDA with nvcc -arch=sm_80, linked with cc + -lcudart.
# Tuolumne:   C with `cc` (cray-mpich), HIP with hipcc --offload-arch=gfx942 (rocm module),
#   linked with cc + -lamdhip64.
# HDF5 (+ async VOL at run time) and PDC come from $AIO_PREFIX (bench/deps/build_deps.sh).
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export AIO_ROOT=${AIO_ROOT:-$(cd "$here/../.." && pwd)}
export AIO_MACHINE=${AIO_MACHINE:-local}
[ "$AIO_MACHINE" = perlmutter ] && export AIO_NODE_TYPE=gpu
_rt=${AIO_GPU_RUNTIME:-} _arch=${AIO_GPU_ARCH:-}   # explicit settings win over the profile
# shellcheck source=/dev/null
source "$AIO_ROOT/bench/machines/$AIO_MACHINE.sh"
: "${AIO_PREFIX:?set AIO_PREFIX}"

src=$AIO_ROOT/src
out=${AIO_GPU_BUILD:-$here/build/$AIO_MACHINE}
mkdir -p "$out"
CC=${AIO_MPICC:-mpicc}
rt=${_rt:-${AIO_GPU_RUNTIME:-none}}
[ -z "$_arch" ] || AIO_GPU_ARCH=$_arch
case ${AIO_GPU_ARCH:-none} in none) unset AIO_GPU_ARCH ;; esac
CFLAGS=(-O2 -Wall -Wextra -I"$src" -I"$here" -I"$AIO_PREFIX/include")
LDFLAGS=(-L"$AIO_PREFIX/lib" -Wl,-rpath,"$AIO_PREFIX/lib")
LIBS=(-lhdf5)

pdc=${AIO_GPU_PDC:-auto}
if [ "$pdc" = auto ]; then [ -e "$AIO_PREFIX/include/pdc.h" ] && pdc=1 || pdc=0; fi
if [ "$pdc" = 1 ]; then
  CFLAGS+=(-DHAVE_PDC)
  grep -q PDCobj_create_coll "$AIO_PREFIX/include/pdc_mpi.h" 2>/dev/null && CFLAGS+=(-DPDC_HAVE_COLL)
  LIBS+=(-lpdc -lpdc_commons -lmercury)
fi

objs=()
cc_obj() { "$CC" "${CFLAGS[@]}" -c "$1" -o "$out/$(basename "${1%.*}").o"; objs+=("$out/$(basename "${1%.*}").o"); }
cc_obj "$here/gpu_dlio.c"
cc_obj "$here/dl_io_hdf5.c"
cc_obj "$here/dl_io_pdc.c"
cc_obj "$src/aio_metrics.c"

case $rt in
  cuda)
    NVCC=${AIO_NVCC:-nvcc}
    arch=${AIO_GPU_ARCH:-sm_80}
    "$NVCC" -O3 -std=c++17 -arch="$arch" -I"$src" -c "$src/gpu_kernels.cu" -o "$out/gpu_kernels.o"
    objs+=("$out/gpu_kernels.o")
    cuda_home=${CUDA_HOME:-${CUDATOOLKIT_HOME:-$(dirname "$(dirname "$(command -v "$NVCC")")")}}
    LIBS+=(-L"$cuda_home/lib64" -Wl,-rpath,"$cuda_home/lib64" -lcublas -lcudart -lstdc++)
    ;;
  hip)
    HIPCC=${AIO_HIPCC:-hipcc}
    arch=${AIO_GPU_ARCH:-gfx942}
    "$HIPCC" -O3 -std=c++17 --offload-arch="$arch" -I"$src" -c "$src/gpu_kernels.hip" -o "$out/gpu_kernels.o"
    objs+=("$out/gpu_kernels.o")
    rocm=${ROCM_PATH:-$(dirname "$(dirname "$(command -v "$HIPCC")")")}
    LIBS+=(-L"$rocm/lib" -Wl,-rpath,"$rocm/lib" -lhipblas -lamdhip64 -lstdc++)
    ;;
  none|"")
    rt=none
    "$CC" "${CFLAGS[@]}" -c "$src/gpu_stub.c" -o "$out/gpu_stub.o"
    objs+=("$out/gpu_stub.o")
    ;;
  *) echo "build.sh: unknown AIO_GPU_RUNTIME=$rt" >&2; exit 2 ;;
esac

"$CC" -o "$out/gpu_dlio" "${objs[@]}" "${LDFLAGS[@]}" "${LIBS[@]}" -lm
echo "built $out/gpu_dlio (runtime=$rt pdc=$pdc machine=$AIO_MACHINE)"
# gpu_ckpt: checkpoint-only training-loop driver (same backends and GPU objects, its own main)
"$CC" "${CFLAGS[@]}" -c "$here/gpu_ckpt.c" -o "$out/gpu_ckpt.o"
"$CC" -o "$out/gpu_ckpt" "$out/gpu_ckpt.o" "${objs[@]:1}" "${LDFLAGS[@]}" "${LIBS[@]}" -lpthread -lm
echo "built $out/gpu_ckpt"
