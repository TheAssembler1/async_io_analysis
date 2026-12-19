/* LD_PRELOAD shim for pdc_server: when each Mercury bulk transfer (the RDMA that moves a region) starts
 * and completes, seen by the server's progress loop. PDC's client cannot tell when an asynchronous
 * transfer finished: start_all returns before the data moves.
 *   cc -O2 -shared -fPIC -I$AIO_PREFIX/include -o libpdcbulktrace.so pdc_bulk_trace.c -ldl -lpthread
 * Writes $AIO_BULK_TRACE.<host>.<pid>.csv: t_start,t_end (CLOCK_REALTIME s),op (0 push = read, 1 pull = write),bytes,ret
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <mercury.h>
#include <mercury_bulk.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>

typedef struct { hg_cb_t cb; void *arg; double t0; int op; hg_size_t size; } rec_t;
static FILE *out;
static pthread_once_t once = PTHREAD_ONCE_INIT;

static double now(void) { struct timespec t; clock_gettime(CLOCK_REALTIME, &t); return t.tv_sec + 1e-9 * t.tv_nsec; }

static void open_log(void)
{
    const char *p = getenv("AIO_BULK_TRACE");
    char host[64] = "", name[4096];
    if (!p || !*p) return;
    gethostname(host, sizeof host - 1);
    snprintf(name, sizeof name, "%s.%s.%d.csv", p, host, (int)getpid());
    if ((out = fopen(name, "w"))) { setvbuf(out, NULL, _IOFBF, 1 << 16); fprintf(out, "t_start,t_end,op,bytes,ret\n"); }
}

static hg_return_t done(const struct hg_cb_info *info)
{
    rec_t r = *(rec_t *)info->arg;
    struct hg_cb_info i = *info;
    if (out) { fprintf(out, "%.6f,%.6f,%d,%llu,%d\n", r.t0, now(), r.op, (unsigned long long)r.size, (int)info->ret); }
    free(info->arg);
    i.arg = r.arg;
    return r.cb(&i);
}

hg_return_t HG_Bulk_transfer(hg_context_t *ctx, hg_cb_t cb, void *arg, hg_bulk_op_t op, hg_addr_t addr,
                             hg_bulk_t oh, hg_size_t oo, hg_bulk_t lh, hg_size_t lo, hg_size_t size, hg_op_id_t *id)
{
    static hg_return_t (*real)(hg_context_t *, hg_cb_t, void *, hg_bulk_op_t, hg_addr_t, hg_bulk_t, hg_size_t,
                               hg_bulk_t, hg_size_t, hg_size_t, hg_op_id_t *);
    rec_t *r;
    hg_return_t ret;
    if (!real) real = dlsym(RTLD_NEXT, "HG_Bulk_transfer");
    pthread_once(&once, open_log);
    if (!out || !(r = malloc(sizeof *r))) return real(ctx, cb, arg, op, addr, oh, oo, lh, lo, size, id);
    *r = (rec_t){cb, arg, now(), (int)op, size};
    if ((ret = real(ctx, done, r, op, addr, oh, oo, lh, lo, size, id)) != HG_SUCCESS) free(r);
    return ret;
}

__attribute__((destructor)) static void fini(void) { if (out) fclose(out); }
