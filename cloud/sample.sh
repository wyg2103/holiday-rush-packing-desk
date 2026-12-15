#!/usr/bin/env bash
# Resolve only the public contest CSVs pinned by the desktop installer.
set -euo pipefail
url=https://raw.githubusercontent.com/isc-chlangle/sc-developer-contest-setup/90f15b90705043aab2cd79092db925acc3604a62/dataset
mkdir -p dataset
while read -r hash path; do
    [[ $path == dataset/* ]] || continue
    [[ $path =~ ^dataset/[A-Za-z]+\.csv$ ]]
    if [[ ! -f $path ]]; then
        curl -fsSL --proto '=https' --retry 2 --connect-timeout 12 --max-time 90 "$url/${path#dataset/}" -o "$path"
    fi
    printf '%s  %s\n' "$hash" "$path" | sha256sum -c -
done < inputs.sha256
python3 -B prepare.py dataset > sample.json
