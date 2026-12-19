#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${PACKING_PASSWORD:?Set a password for this isolated SCO demo before installing}"
runtime=.packing-runtime
mkdir -p "$runtime"/{dataset,webgateway/durable}
gateway=https://raw.githubusercontent.com/intersystems-community/sco-community-setup-example/6e0119435e209739f59cb325ce68c5f5433b1f76/webgateway
dataset=https://raw.githubusercontent.com/isc-chlangle/sc-developer-contest-setup/90f15b90705043aab2cd79092db925acc3604a62/dataset
# A failed download must leave the working gateway and dataset intact.
fetch_input() {
  local source=$1 destination=$2 expected=$3
  local temp="$destination.part"
  if [[ -f $destination ]] && [[ $(sha256sum "$destination" | cut -d' ' -f1) == "$expected" ]]; then
    return
  fi
  local flags=(-fsSL --connect-timeout 12 --max-time 90 --speed-time 15 --speed-limit 100)
  if ! "$transport" "${flags[@]}" --retry 1 "$source" > "$temp"; then
    if [[ -z ${WSL_DISTRO_NAME:-} || $transport != curl ]] || ! command -v curl.exe >/dev/null; then
      return 1
    fi
    echo "Retrying the pinned inputs through Windows curl." >&2
    transport=curl.exe
    "$transport" "${flags[@]}" --retry 2 "$source" > "$temp"
  fi
  printf '%s  %s\n' "$expected" "$temp" | sha256sum --check --status || {
    echo "Input checksum mismatch for $destination" >&2
    return 1
  }
  mv "$temp" "$destination"
}
transport=curl
while read -r hash path; do
  case "$path" in
    webgateway/*) source=$gateway ;;
    dataset/*) source=$dataset ;;
    *) echo "Unknown input $path" >&2; exit 1 ;;
  esac
  # WSL forwards standard input to Windows tools. Keep the manifest private to read.
  fetch_input "$source/${path#*/}" "$runtime/$path" "$hash" </dev/null
done < inputs.sha256
python3 -B prepare.py "$runtime/dataset" > "$runtime/sample.json.part"
mv "$runtime/sample.json.part" "$runtime/sample.json"
# On the pinned SCO image the first boot can report a build-node change
# and preserve a build journal. Finish that boot before a clean restart.
# This also refreshes long-lived Embedded Python workers on an upgrade.
docker compose up -d sco
container=$(docker compose ps -q sco)
wait_for_sc() {
  for attempt in {1..40}; do
    if docker exec -i "$container" iris session IRIS -U SC <<< 'write !,$namespace,! halt' 2>/dev/null | grep -qx 'SC'; then
      return 0
    fi
    sleep 3
  done
  echo "SC namespace did not start" >&2
  return 1
}
wait_for_sc
docker exec "$container" mkdir -p /tmp/packing-desk
docker cp Packing.Install.cls "$container:/tmp/packing-desk/"
docker exec -i "$container" iris session IRIS -U SC <<'OBJECTSCRIPT' | tee "$runtime/restart.log"
set sc=$system.OBJ.Load("/tmp/packing-desk/Packing.Install.cls","ck")
if $system.Status.IsOK(sc) do ##class(Packing.Install).PrepareRestart()
halt
OBJECTSCRIPT
grep -qx 'PACKING_RESTART_READY' "$runtime/restart.log"
echo "Restarting the demo SCO once to load the application."
docker compose stop -t 120 sco
docker cp src/cls/HolidayRush/Interfaces.cls "$container:/tmp/packing-desk/HolidayRush.Interfaces.cls"
for file in Packing.Receipt.cls Packing.ReceiptCube.cls Packing.Observation.cls Packing.WeatherCube.cls Packing.API.cls \
    Packing.WeatherProduction.cls Packing.WeatherService.cls Packing.WeatherOperation.cls Packing.Dashboard.cls \
    Packing.DispatchFact.cls Packing.DispatchCube.cls Packing.StockFact.cls Packing.StockCube.cls \
    desk.py decisions.py planning.py weather.py client.py dashboard.html desk.css desk.js docs/mark.svg "$runtime/sample.json"; do
  docker cp "$file" "$container:/tmp/packing-desk/"
done
date -u +%s > "$runtime/install-start"
docker compose up -d --wait --wait-timeout 180
wait_for_sc
docker exec -i -e PACKING_PASSWORD -e PACKING_CI_FIXTURES "$container" iris session IRIS -U SC <<'OBJECTSCRIPT' | tee "$runtime/install.log"
do ##class(Packing.Install).Run()
halt
OBJECTSCRIPT
grep -qx 'PACKING_INSTALL_OK' "$runtime/install.log"
python3 -B install-kpis.py
echo "Packing Desk is ready at http://127.0.0.1:${PACKING_PORT:-52773}/packing/"
