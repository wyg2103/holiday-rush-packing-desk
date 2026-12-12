#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${PACKING_PASSWORD:?Set a password for this isolated SCO demo before installing}"
runtime=.packing-runtime
mkdir -p "$runtime"/{dataset,webgateway/durable}
gateway=https://raw.githubusercontent.com/intersystems-community/sco-community-setup-example/6e0119435e209739f59cb325ce68c5f5433b1f76/webgateway
dataset=https://raw.githubusercontent.com/isc-chlangle/sc-developer-contest-setup/90f15b90705043aab2cd79092db925acc3604a62/dataset
# Some WSL networks reset Linux TLS connections to raw.githubusercontent.com.
# Windows curl can use the host's network path without disabling TLS checks.
fetch_input() {
  local source=$1 destination=$2
  if ! "$transport" -fsSL --connect-timeout 12 --max-time 90 --retry 2 "$source" > "$destination"; then
    if [[ -z ${WSL_DISTRO_NAME:-} || $transport != curl ]] || ! command -v curl.exe >/dev/null; then
      return 1
    fi
    echo "Retrying the pinned inputs through Windows curl." >&2
    transport=curl.exe
    "$transport" -fsSL --connect-timeout 12 --max-time 90 --retry 2 "$source" > "$destination"
  fi
}
transport=curl
for name in CSP.conf CSP.ini; do
  fetch_input "$gateway/$name" "$runtime/webgateway/$name"
done
for name in locations products productInventory suppliers purchaseOrders purchaseOrderLines supplyShipments supplyShipmentLines \
            BOM salesOrders salesOrderLines salesShipments salesShipmentLines; do
  fetch_input "$dataset/$name.csv" "$runtime/dataset/$name.csv"
done
python3 -B prepare.py "$runtime/dataset" > "$runtime/sample.json"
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
echo "Restarting the demo SCO once to load the application."
docker compose stop -t 120 sco
for file in Packing.Install.cls Packing.Receipt.cls Packing.ReceiptCube.cls Packing.Observation.cls Packing.WeatherCube.cls Packing.API.cls \
    Packing.WeatherProduction.cls Packing.WeatherService.cls Packing.WeatherOperation.cls Packing.Dashboard.cls \
    Packing.DispatchFact.cls Packing.DispatchCube.cls Packing.StockFact.cls Packing.StockCube.cls \
    desk.py planning.py weather.py client.py dashboard.html desk.css desk.js "$runtime/sample.json"; do
  docker cp "$file" "$container:/tmp/packing-desk/"
done
docker compose up -d --wait --wait-timeout 180
wait_for_sc
docker exec -i -e PACKING_PASSWORD -e PACKING_CI_FIXTURES "$container" iris session IRIS -U SC <<'OBJECTSCRIPT' | tee "$runtime/install.log"
set sc=$system.OBJ.Load("/tmp/packing-desk/Packing.Install.cls","ck")
if $system.Status.IsOK(sc) do ##class(Packing.Install).Run()
halt
OBJECTSCRIPT
grep -qx 'PACKING_INSTALL_OK' "$runtime/install.log"
python3 -B install-kpis.py
echo "Packing Desk is ready at http://127.0.0.1:${PACKING_PORT:-52773}/packing/"
