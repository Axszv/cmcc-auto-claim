#!/usr/bin/env bash
# 等待 Redroid 内的 Android 完成启动。思路来自 Axszv/etalien-online-runner。
set -euo pipefail

out="${1:-diagnostics}"
container="${REDROID_CONTAINER:-redroid}"
mkdir -p "$out"

for attempt in $(seq 1 30); do
  running="$(docker inspect --format '{{.State.Running}}' "$container" 2>/dev/null || true)"
  boot=""
  if [[ "$running" == "true" ]]; then
    boot="$(timeout --kill-after=2s 5s docker exec "$container" \
      /system/bin/getprop sys.boot_completed 2>>"$out/getprop-errors.txt" | tr -d '\r' || true)"
  fi
  printf 'attempt=%s running=%s boot=%s\n' "$attempt" "$running" "$boot" \
    | tee -a "$out/boot-progress.txt"
  [[ "$boot" == "1" ]] && {
    docker exec "$container" /system/bin/getprop > "$out/getprop.txt"
    exit 0
  }
  [[ "$running" != "true" ]] && break
  sleep 2
done

docker logs --timestamps "$container" > "$out/redroid.log" 2>&1 || true
echo "Android inside Redroid did not boot" >&2
exit 2
