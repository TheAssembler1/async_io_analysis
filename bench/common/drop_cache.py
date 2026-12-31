#!/usr/bin/env python3
"""Drop this node's page cache of every file below the given directories (no root needed).

fsync (dirty pages cannot be dropped) + posix_fadvise(DONTNEED) on each file. Run one per node
before a timed read, or the reads come from memory when the same node staged or read the files.
"""
import os
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor


def cached_gib():
    with open("/proc/meminfo") as f:
        return next(int(l.split()[1]) for l in f if l.startswith("Cached:")) / 1048576.0


def drop(path):
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return 1
    try:
        os.fsync(fd)
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        return 0
    except OSError:
        return 1
    finally:
        os.close(fd)


t0, before = time.time(), cached_gib()
files = [os.path.join(r, f) for d in sys.argv[1:] for r, _, fs in os.walk(d) for f in fs]
with ThreadPoolExecutor(16) as ex:
    failed = sum(ex.map(drop, files))
print("drop_cache: %s: %d files, %d failed, page cache %.1f -> %.1f GiB, %.1f s"
      % (socket.gethostname(), len(files), failed, before, cached_gib(), time.time() - t0), flush=True)
