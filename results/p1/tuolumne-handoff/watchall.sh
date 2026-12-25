# one watcher for scale, fc and xr; exits on a failed config, all three sets done, login closed, or 1h50m
for i in $(seq 22); do
 o=$(timeout 60 ssh -o BatchMode=yes tuolumne 'cd /p/lustre5/$USER/aio_p1/s10; for f in scale fc xr; do echo "$f $(flux jobs -a -n --format="{status_abbrev}" $(cut -d" " -f3 $f/submitted.txt) 2>/dev/null | sort | uniq -c | paste -sd" ")"; done; cat scale/results-?/*.status fc/results/*.status xr/results*/*.status 2>/dev/null | awk -F, "\$2!=0{print \"BAD\",\$0}"' 2>/dev/null) || { ssh -O check tuolumne 2>/dev/null || { echo "login closed"; exit; }; }
 nb=$(echo "$o" | grep -c BAD); [ "$nb" -gt "${1:-0}" ] && { echo "$o"; exit; }
 if [ -n "$o" ] && [ "$o" != "$last" ] && [ -n "$last" ]; then
   # report when any set finishes completely
   for s in scale fc xr; do a=$(echo "$last" | grep "^$s " | grep -cE " (S|R)( |$)"); b=$(echo "$o" | grep "^$s " | grep -cE " (S|R)( |$)"); [ "$a" = 1 ] && [ "$b" = 0 ] && { echo "$o"; echo "$s done"; exit; }; done
 fi
 last=$o; sleep 300
done; echo "$o"; echo window over
