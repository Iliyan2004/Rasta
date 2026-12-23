#!/bin/sh
# Downloads the ready-made map files (380 MB) from the branch map-data of this repository into data/. Nothing happens if they are there already.
cd "$(dirname "$0")/../data" || exit 1
URL=https://raw.githubusercontent.com/Iliyan2004/rasta/map-data
curl -fsSL "$URL/list.sha256" -o list.new || { rm -f list.new; [ -f roads.bin ] && exit 0; echo "The map could not be downloaded. Check the internet connection."; exit 1; }
if shasum -a 256 -c list.new >/dev/null 2>&1; then rm list.new; exit 0; fi
for f in $(awk '{print $2}' list.new); do
    grep " $f\$" list.new | shasum -a 256 -c - >/dev/null 2>&1 && continue
    echo "$f"; rm -f "$f.new"
    for p in $(curl -fsSL "$URL/parts" | grep "^$f\."); do curl -fL --retry 3 --progress-bar "$URL/$p" >> "$f.new" || { rm -f "$f.new" list.new; echo "The download broke off. Run this again."; exit 1; }; done
    mv "$f.new" "$f"
done
shasum -a 256 -c list.new >/dev/null; r=$?; rm list.new; [ $r = 0 ] || { echo "A map file is damaged. Run this again."; exit 1; }
