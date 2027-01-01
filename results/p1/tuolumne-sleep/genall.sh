set -e; cd /p/lustre5/$USER/aio_p1/s10; J=jobs/tuolumne; J16=jobs-n16/tuolumne; g="python3 gensleep.py"
W=T1-0107,T1-0108,T1-0109,T1-0110,T1-0111,T1-0112,T1-0089
w(){ local n=$(printf %03d $1); echo $W | sed "s/T1/S${n}a-T1/g"; }
$g hm8 pbatch 150m $J/T1-0100_dgemm_vpic_io_n8.flux T1-0107-N8,T1-0108-N8,T1-0109-N8,T1-0110-N8,T1-0111-N8,T1-0112-N8,T1-0113,T1-0114,T1-0115,T1-0116,T1-0117,T1-0118,T1-0119,T1-0120,T1-0121,T1-0122,T1-0123,T1-0124
$g place8 pbatch 80m $J/T1-0100_dgemm_vpic_io_n8.flux T1-0100,T1-0101,T1-0102,T1-0103,T1-0104,T1-0105
for n in 1 2 4 32; do $g weak$n pbatch src scale/jobs/dgemm_n${n}_a.flux $(w $n); done
$g weak64 pbatch 165m scale/jobs/dgemm_n64_a.flux $(w 64)
$g n16 pbatch src $J/T1-0107_dgemm_vpic_io_n16.flux T1-0107,T1-0108,T1-0109,T1-0110,T1-0111,T1-0112 PREFIX=SLN16-
$g n16r pbatch 120m $J16/T1-0088_dgemm_vpic_io_n16.flux T1-0089,T1-0101,T1-0102,T1-0103,T1-0104,T1-0105,T1-0106,T1-0107,T1-0108,T1-0109,T1-0110,T1-0111,T1-0112 PREFIX=SLN16r-
for f in $J/T2-02{07,13,19,25,31,37}_dgemm_vpic_io_n16.flux $J/T5-01{69,73,77,81,85,89,93}_dgemm_bd_cats_io_n16.flux $J/T5-02{25,29,33,37}_halo_bd_cats_io_n*.flux; do
  ids=$(grep -oE 'AIO_CONFIG_ID=\S+' $f | cut -d= -f2 | paste -sd,); $g $(basename $f | cut -d_ -f1) pbatch src $f $ids; done
for x in s l; do f=fc/jobs/dgemm_$x.flux; $g fc_$x pbatch src $f $(grep -oE 'AIO_CONFIG_ID=\S+' $f | cut -d= -f2 | paste -sd,); done
rm -f sleep/jobs/hm8a.flux
grep -hoE 'AIO_CONFIG_ID=\S+' $(ls sleep/jobs/*.flux) | sort | uniq -d
