import sys
p=sys.argv[1]; s=open(p).read()
anchor='if [ "$role" = client ]; then\n  base=$(base_of "$lr")'
assert s.count(anchor)==1
add='''if [ "$role" = client ] && [ "$pl" = spare ]; then
  # core-sharing test, "few cores given up": the last core of each of the 8 NUMA domains is spare;
  # ranks fill the other cores, NUMA by NUMA (15 per domain at 120 ranks/node). The main thread runs on
  # the rank's core; every thread it starts runs on its domain's spare core (libspare_affinity.so).
  nd=8; per=$(( ncores / nd )); rk=$(( per - 1 ))
  n=$(( lr / rk )); k=$(( lr % rk )); main=$(core_at $(( n * per + k ))); sp=$(core_at $(( n * per + rk )))
  mo=$main; [ -n "${sib[$main]}" ] && mo+=",${sib[$main]}"; so=$sp; [ -n "${sib[$sp]}" ] && so+=",${sib[$sp]}"
  async=$sp; mask="$mo,$so"
  export AIO_MAINONLY_CPUS=$mo AIO_SPARE_CPUS=$so LD_PRELOAD=$AIO_ROOT/bench/common/libspare_affinity.so${LD_PRELOAD:+:$LD_PRELOAD}
elif '''
s=s.replace(anchor, add+anchor[3:],1)
# no ABT_SET_AFFINITY for spare (the shim places the ES thread)
a2='if [ "$role" = client ] && [ "${AIO_DM:-}" = hdf5 ] && [ "${AIO_MODE:-}" = async ]; then'
assert s.count(a2)==1
s=s.replace(a2,'if [ "$role" = client ] && [ "${AIO_DM:-}" = hdf5 ] && [ "${AIO_MODE:-}" = async ] && [ "$pl" != spare ]; then')
open(p,'w').write(s)
