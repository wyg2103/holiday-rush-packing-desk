#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${PACKING_PASSWORD:?Set a password for this isolated SCO demo before installing}"
runtime=.packing-runtime
mkdir -p "$runtime"/{dataset,webgateway/durable}
gateway=https://raw.githubusercontent.com/intersystems-community/sco-community-setup-example/6e0119435e209739f59cb325ce68c5f5433b1f76/webgateway
dataset=https://raw.githubusercontent.com/isc-chlangle/sc-developer-contest-setup/90f15b90705043aab2cd79092db925acc3604a62/dataset
for name in CSP.conf CSP.ini; do
  curl -fsSL --retry 3 "$gateway/$name" -o "$runtime/webgateway/$name"
done
for name in locations products productInventory suppliers purchaseOrders purchaseOrderLines supplyShipments supplyShipmentLines; do
  curl -fsSL --retry 3 "$dataset/$name.csv" -o "$runtime/dataset/$name.csv"
done
python3 -B prepare.py "$runtime/dataset" > "$runtime/sample.json"
docker compose up -d
container=$(docker compose ps -q sco)
ready=false
for attempt in {1..40}; do
  if docker exec -i "$container" iris session IRIS -U SC <<< 'write !,$namespace,! halt' 2>/dev/null | grep -qx 'SC'; then
    ready=true
    break
  fi
  sleep 3
done
if [[ "$ready" != true ]]; then echo "SC namespace did not start"; exit 1; fi
docker exec "$container" mkdir -p /tmp/packing-desk
for file in Packing.Install.cls Packing.Receipt.cls Packing.ReceiptCube.cls Packing.Observation.cls Packing.WeatherCube.cls Packing.API.cls \
    Packing.WeatherProduction.cls Packing.WeatherService.cls Packing.WeatherOperation.cls Packing.Dashboard.cls \
    desk.py weather.py client.py dashboard.html "$runtime/sample.json"; do
  docker cp "$file" "$container:/tmp/packing-desk/"
done
docker exec -i -e PACKING_PASSWORD -e PACKING_CI_FIXTURES "$container" iris session IRIS -U SC <<'OBJECTSCRIPT' | tee "$runtime/install.log"
set sc=$system.OBJ.Load("/tmp/packing-desk/Packing.Install.cls","ck")
if $system.Status.IsOK(sc) do ##class(Packing.Install).Run()
halt
OBJECTSCRIPT
grep -qx 'PACKING_INSTALL_OK' "$runtime/install.log"
python3 -B install-kpis.py
echo 'Packing Desk is ready at http://127.0.0.1:52773/packing/'
