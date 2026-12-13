#!/usr/bin/env bash
set -euo pipefail

task="$1"
store="$2"
crane="$3"
image="ghcr.io/scaleapi/swe-bench_pro-v2:$task"
dest="$store/$task"
if [[ -f "$dest/image.json" && -d "$dest/root" ]]; then
    exit 0
fi
mkdir -p "$store"
staging=$(mktemp -d "$store/staging.XXXXXXXX")
trap 'chmod -R u+w "$staging" 2>/dev/null || true; rm -rf "$staging"' EXIT
digest=$("$crane" digest "$image")
pinned="${image%:*}@$digest"
"$crane" config --platform linux/amd64 "$pinned" > "$staging/image.json"
printf '%s\n' "$pinned" > "$staging/image.ref"
mkdir "$staging/root"
"$crane" export --platform linux/amd64 "$pinned" - |
    tar --extract --directory="$staging/root" --no-same-owner --no-same-permissions         --exclude='./dev/*' --exclude='dev/*'
mv -T "$staging" "$dest"
trap - EXIT
