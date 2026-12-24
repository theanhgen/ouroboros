#!/bin/sh
# One bounded round of the hunt: wait until the Pi is cool and idle, search 20 minutes, stop.
# systemd restarts it; nothing here touches the network, the agent or the repository.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
state=${STATE_DIRECTORY:-$here/state}
max=${MAX_TEMP_C:-65}
mkdir -p "$state/bin" "$state/hunt"

temp() { t=$(cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null || echo 0); echo $((t / 1000)); }

for p in wom2 womk womt; do
    [ "$state/bin/$p" -nt "$here/search/$p.c" ] || gcc -O3 -std=gnu99 -o "$state/bin/$p" "$here/search/$p.c" -lm
done
# Work on a copy so the checkout stays clean; keep finds already made there.
cp -ru "$here"/check "$here"/data "$here"/*.py "$state/hunt/"
mkdir -p "$state/hunt/log" "$state/hunt/candidates"
cp -n "$here"/candidates/*.json "$state/hunt/candidates/" 2>/dev/null || true
cd "$state/hunt"

while [ "$(temp)" -ge $((max - 10)) ]; do sleep 60; done
case $(( $(date +%s) / 1200 % 3 )) in
    0) set -- python3 huntk.py "$state/bin/womk" 1200 60 12-40 3,4,5,6,7,8,10,12,14,16,24,32 ;;
    1) set -- python3 huntt.py "$state/bin/womt" 1200 120 7:3,4,5,6 8:3,4,5,6,7 9:3,4,5,6 ;;
    2) set -- python3 hunt2.py "$state/bin/wom2" 1200 7:14,15,17 8:14,15,20,24,26,28,30 9:14,20,24,27,28,40,50 10:24,40,51,56 ;;
esac
"$@" &
pid=$!
trap 'pkill -P $pid 2>/dev/null || true; kill $pid 2>/dev/null || true' EXIT INT TERM
while kill -0 $pid 2>/dev/null; do
    if [ "$(temp)" -ge "$max" ]; then echo "$(temp) C: stopping this round"; exit 0; fi
    sleep 10
done
