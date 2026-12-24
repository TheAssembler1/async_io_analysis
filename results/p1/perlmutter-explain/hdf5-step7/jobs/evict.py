# evict clean page-cache pages of every file under argv[1] once a second (posix_fadvise DONTNEED; no root needed)
import os, sys, time
root = sys.argv[1]
while True:
    for d, _, fs in os.walk(root):
        for f in fs:
            try:
                fd = os.open(os.path.join(d, f), os.O_RDONLY)
                os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
                os.close(fd)
            except OSError:
                pass
    time.sleep(1)
