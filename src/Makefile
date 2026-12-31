# Build aio_bench against the dependency stack of bench/deps/build_deps.sh.
#
#   make                              local: mpicc, OpenBLAS, HDF5+ADIOS2 from $(DEPS), no GPU
#   make MPICC=cc BLAS=libsci         Cray (Perlmutter/Tuolumne): cc wrapper, cray-libsci
#   make PDC=1                        also build the PDC backend (PDC + Mercury in $(PDC_DIR))
#   make GPU=cuda | GPU=hip           GPU kernels from gpu_kernels.cu / gpu_kernels.hip
#                                     (default GPU=none: gpu_stub.c)
#
# Variables (all overridable on the command line or from the environment):
#   DEPS / AIO_PREFIX   install prefix of hdf5, adios2 (and pdc, mercury)
#   MPICC               MPI C compiler (AIO_MPICC from bench/machines/*.sh)
#   BLAS                openblas | libsci | custom (then set BLAS_CFLAGS / BLAS_LIBS)
#   OPENBLAS_DIR        OpenBLAS prefix if not in the system paths
#   ADIOS2=0            build without the ADIOS2 backend
#   ARCHFLAGS           default -march=native (empty on Cray: the wrapper sets the target)
#   NVCC / CUDA_ARCH, HIPCC / HIP_ARCH   GPU compilers and targets
AIO_PREFIX ?= $(abspath ../deps/install)
DEPS     ?= $(AIO_PREFIX)
AIO_MPICC ?= mpicc
MPICC    ?= $(AIO_MPICC)
BLAS     ?= $(if $(filter cc,$(notdir $(MPICC))),libsci,openblas)
ADIOS2   ?= 1
PDC      ?= 0
GPU      ?= none
comma    := ,
PDC_DIR     ?= $(DEPS)
MERCURY_DIR ?= $(PDC_DIR)

ifeq ($(notdir $(MPICC)),cc)
  ARCHFLAGS ?=
else
  ARCHFLAGS ?= -march=native
endif

CC      = $(MPICC)
CFLAGS  = -O2 $(ARCHFLAGS) -Wall -Wextra -Wno-unused-parameter -I$(DEPS)/include
LDFLAGS = -L$(DEPS)/lib -Wl,-rpath,$(DEPS)/lib
LIBS    = -lhdf5 -lm

# ---- BLAS (mt-dgemm) ----
ifeq ($(BLAS),openblas)
  ifdef OPENBLAS_DIR
    BLAS_CFLAGS ?= -I$(OPENBLAS_DIR)/include
    BLAS_LIBS   ?= -L$(OPENBLAS_DIR)/lib -Wl,-rpath,$(OPENBLAS_DIR)/lib -lopenblas
  else
    BLAS_CFLAGS ?= $(shell pkg-config --cflags openblas 2>/dev/null)
    BLAS_LIBS   ?= -lopenblas
  endif
else ifeq ($(BLAS),libsci)
  # cray-libsci is linked by the Cray compiler wrapper (module cray-libsci).
  BLAS_CFLAGS ?=
  BLAS_LIBS   ?=
endif
CFLAGS += $(BLAS_CFLAGS)
LIBS   += $(BLAS_LIBS)

OBJS = aio_bench.o aio_metrics.o kernels.o io_hdf5.o io_adios2.o io_pdc.o \
       kernels/mt_dgemm.o kernels/stream_triad.o kernels/minighost_bspma.o kernels/npb_ep.o

ifeq ($(ADIOS2),1)
  CFLAGS += -DHAVE_ADIOS2
  LIBS   += -ladios2_c_mpi -ladios2_c
endif
ifeq ($(PDC),1)
  # -isystem: pdc_logger.h defines static variables it does not use (-Wunused-variable)
  CFLAGS += -DHAVE_PDC $(foreach d,$(sort $(PDC_DIR) $(MERCURY_DIR)),-isystem $(d)/include)
  LDFLAGS += $(foreach d,$(filter-out $(DEPS),$(sort $(PDC_DIR) $(MERCURY_DIR))),-L$(d)/lib -Wl$(comma)-rpath$(comma)$(d)/lib)
  LIBS   += -lpdc -lpdc_commons -lmercury -lpthread
endif

# ---- GPU kernels (sources owned by the GPU workload; see gpu_api.h) ----
NVCC      ?= nvcc
CUDA_ARCH ?= native
HIPCC     ?= hipcc
HIP_ARCH  ?= gfx942
ifeq ($(GPU),cuda)
  OBJS += gpu_kernels.o
  CUDA_HOME ?= $(patsubst %/bin/nvcc,%,$(shell command -v $(NVCC) 2>/dev/null))
  LIBS += $(if $(CUDA_HOME),-L$(CUDA_HOME)/lib64 -Wl$(comma)-rpath$(comma)$(CUDA_HOME)/lib64) -lcublas -lcudart -lstdc++
else ifeq ($(GPU),hip)
  OBJS += gpu_kernels_hip.o
  ROCM_PATH ?= /opt/rocm
  LIBS += -L$(ROCM_PATH)/lib -Wl,-rpath,$(ROCM_PATH)/lib -lhipblas -lamdhip64 -lstdc++
else
  OBJS += gpu_stub.o
endif


aio_bench: $(OBJS)
	$(CC) -o $@ $^ $(LDFLAGS) $(LIBS)

%.o: %.c aio_bench.h aio_metrics.h
	$(CC) $(CFLAGS) -c $< -o $@

gpu_stub.o: gpu_stub.c gpu_api.h aio_bench.h

gpu_kernels.o: gpu_kernels.cu gpu_api.h
	$(NVCC) -O2 -arch=$(if $(filter native,$(CUDA_ARCH)),native,sm_$(CUDA_ARCH)) -I. -c $< -o $@

gpu_kernels_hip.o: gpu_kernels.hip gpu_kernels.cu gpu_api.h
	$(HIPCC) -O2 --offload-arch=$(HIP_ARCH) -I. -x hip -c $< -o $@

clean:
	rm -f *.o kernels/*.o aio_bench

.PHONY: clean
