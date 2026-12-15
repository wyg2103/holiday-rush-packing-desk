#!/usr/bin/env bash
# Exercise the local component in an expendable SCO instance, without publishing.
set -euo pipefail
root=$(cd "$(dirname "$0")" && pwd)
image=$(cd "$root" && docker compose config --images sco)
expected=containers.intersystems.com/intersystems/supplychainorchestrator-community:2026.1-1.7.3@sha256:b3f81d4a530251b9ed937125599b5f9c1fbde8f9b965b1a9f2098ec1febf6197
[[ $image == "$expected" ]] || { echo "Unexpected SCO image" >&2; exit 1; }

container=$(docker run --rm -d "$image")
[[ $container =~ ^[0-9a-f]{64}$ ]] || { echo "Missing container ID" >&2; exit 1; }
trap 'docker stop -t 120 "$container" >/dev/null' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
for attempt in {1..60}; do
  if docker exec -i "$container" iris session IRIS -U SC <<< 'write !,$namespace,! halt' 2>/dev/null | grep -qx SC; then
    break
  fi
  if [[ $attempt == 60 ]]; then echo "SC namespace did not start" >&2; exit 1; fi
  sleep 3
done

installer() {
  if [[ -n ${IPM_INSTALLER:-} ]]; then
    cat -- "$IPM_INSTALLER"
  else
    curl -fsSL --proto '=https' --connect-timeout 15 --max-time 150 \
      https://github.com/intersystems/ipm/releases/download/v0.10.11/zpm-0.10.11.xml
  fi
}
installer | docker exec -i "$container" sh -c 'cat > /tmp/packing-ipm.xml'
digest=9dcb6a893183e70ad4d128921ef356adece9994c0773bef595de541e7e9599a4
printf '%s  /tmp/packing-ipm.xml\n' "$digest" | docker exec -i "$container" sha256sum -c -
docker exec "$container" mkdir -p /tmp/holiday-rush/src/cls/HolidayRush
for file in module.xml LICENSE src/cls/HolidayRush/Interfaces.cls; do
  docker cp "$root/$file" "$container:/tmp/holiday-rush/$file"
done

# IRIS can exit zero after a failed command. Require positive evidence for each step.
session() {
  local marker
  if ! output=$(docker exec -i "$container" iris session IRIS -U %SYS 2>&1 | sed -E $'s/\033\\[[0-9;]*m//g'); then
    echo "$output" >&2
    exit 1
  fi
  if grep -Eq 'ERROR #[0-9]+|Installation failed| (FAILURE|FAILED)|<(UNDEFINED|CLASS DOES NOT EXIST|SYNTAX|METHOD DOES NOT EXIST)>' <<< "$output"; then
    echo "$output" >&2
    exit 1
  fi
  for marker in "$@"; do
    grep -Fq "$marker" <<< "$output" || { echo "$output" >&2; echo "Missing: $marker" >&2; exit 1; }
    echo "$marker"
  done
}
session 'IPM.Installer: Installation succeeded' 'INSTALL_STATUS=1' <<'IRIS'
set sc=$system.OBJ.Load("/tmp/packing-ipm.xml","ck")
write !,"INSTALL_STATUS=",$system.Status.IsOK(sc),!
halt
IRIS

session 'Mapping %IPM package in %SYS equivalently to SC' 'Done.' 'NAMESPACE=SC' 'Activate SUCCESS' 'Package SUCCESS' <<'IRIS'
zpm "enable -map -ns SC"
zn "SC"
write !,"NAMESPACE=",$namespace,!
zpm "load /tmp/holiday-rush"
zpm "package holiday-rush-packing-desk -path /tmp/desk"
halt
IRIS
docker exec "$container" test -s /tmp/desk.tgz

session 'Clean SUCCESS' 'COMPONENT AFTER REMOVAL=0' <<'IRIS'
zn "SC"
zpm "uninstall holiday-rush-packing-desk"
write !,"COMPONENT AFTER REMOVAL=",##class(%Dictionary.ClassDefinition).%ExistsId("HolidayRush.Interfaces"),!
halt
IRIS

session 'Activate SUCCESS' 'SUMMARY|' <<'IRIS'
zn "SC"
zpm "load /tmp/desk.tgz"
set report=##class(HolidayRush.Interfaces).MessageSummary()
write !,"SUMMARY|",report.%ToJSON(),!
halt
IRIS
python3 -B -c '
import json, sys
line, = [row for row in sys.stdin if row.startswith("SUMMARY|")]
report = json.loads(line.partition("|")[2])
if report.get("limit") != 1000 or not isinstance(report.get("targets"), list):
    raise SystemExit("Invalid interface summary")
print("Verified request limit 1000, targets:", len(report["targets"]))
' <<< "$output"
echo PACKING_IPM_OK
