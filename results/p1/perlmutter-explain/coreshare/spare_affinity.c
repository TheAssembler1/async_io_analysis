/* LD_PRELOAD shim for the core-sharing test, placement "spare" (bench/common/aio_bind.sh in root-cs):
 * pins the process's main thread to AIO_MAINONLY_CPUS and every thread it creates afterwards
 * (async VOL / ADIOS2 / MPI progress threads) to AIO_SPARE_CPUS. Build: /usr/bin/gcc -O2 -shared -fPIC -o
 * libspare_affinity.so spare_affinity.c -ldl -lpthread */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <pthread.h>
#include <sched.h>
#include <stdlib.h>
#include <string.h>
static cpu_set_t spare, mainset; static int on;
static void parse(const char *s, cpu_set_t *set) {
    CPU_ZERO(set); char *d = strdup(s), *sv = NULL;
    for (char *t = strtok_r(d, ",", &sv); t; t = strtok_r(NULL, ",", &sv)) CPU_SET(atoi(t), set);
    free(d);
}
__attribute__((constructor)) static void init(void) {
    const char *a = getenv("AIO_SPARE_CPUS"), *b = getenv("AIO_MAINONLY_CPUS");
    if (!a || !b || !*a || !*b) return;
    parse(a, &spare); parse(b, &mainset); on = 1;
    sched_setaffinity(0, sizeof mainset, &mainset);
}
struct tramp { void *(*f)(void *); void *arg; };
static void *start(void *p) {
    struct tramp t = *(struct tramp *)p; free(p);
    sched_setaffinity(0, sizeof spare, &spare);
    return t.f(t.arg);
}
int pthread_create(pthread_t *th, const pthread_attr_t *attr, void *(*f)(void *), void *arg) {
    static int (*real)(pthread_t *, const pthread_attr_t *, void *(*)(void *), void *);
    if (!real) real = dlsym(RTLD_NEXT, "pthread_create");
    if (!on) return real(th, attr, f, arg);
    struct tramp *t = malloc(sizeof *t); t->f = f; t->arg = arg;
    int rc = real(th, attr, start, t);
    if (rc) free(t);
    return rc;
}
