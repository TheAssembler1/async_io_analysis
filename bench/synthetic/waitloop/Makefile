# Build:  make            (local: mpicc + OpenBLAS)
#         make MPICC=cc BLAS=libsci   (Perlmutter: Cray wrapper links cray-libsci)
SRC   = ../../../src
MPICC ?= mpicc
CC    = $(MPICC)
CFLAGS ?= -O2 -g
CFLAGS += -I$(SRC) -pthread
ifeq ($(BLAS),libsci)
  LIBS =
else
  LIBS = -lopenblas
endif
OBJS = waitloop.o kernels.o mt_dgemm.o stream_triad.o minighost_bspma.o gpu_stub.o
waitloop: $(OBJS)
	$(CC) -o $@ $^ -pthread $(LIBS) -lm
waitloop.o: waitloop.c
	$(CC) $(CFLAGS) -c $< -o $@
kernels.o gpu_stub.o: %.o: $(SRC)/%.c
	$(CC) $(CFLAGS) -c $< -o $@
mt_dgemm.o stream_triad.o minighost_bspma.o: %.o: $(SRC)/kernels/%.c
	$(CC) $(CFLAGS) -c $< -o $@
clean:
	rm -f waitloop *.o
