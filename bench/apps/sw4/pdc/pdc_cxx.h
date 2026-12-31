// PDC's headers have no extern "C" guards, so C++ code must add the linkage itself. The C and MPI
// headers they include are pulled in first: those must keep their own (C++) linkage.
#ifndef SW4_PDC_CXX_H
#define SW4_PDC_CXX_H
#include <mpi.h>
#include <math.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <time.h>
extern "C" {
#include "pdc.h"
}
#endif
