#!/usr/bin/env bash
set -euo pipefail
repo="$1"
revision="$2"
destination="$3"
if [[ -d "$destination/.git" ]]; then exit 0; fi
staging="$(mktemp -d "${destination%/*}/.source.XXXXXXXX")"
trap 'rm -rf "$staging"' EXIT
curl --fail --silent --show-error --location --retry 2 --max-time 160 \
    "https://codeload.github.com/$repo/tar.gz/$revision" -o "$staging/source.tar.gz"
mkdir "$staging/tree"
tar -xzf "$staging/source.tar.gz" --strip-components=1 -C "$staging/tree"
git -C "$staging/tree" init -q
git -C "$staging/tree" add -f -A
git -C "$staging/tree" -c user.name=Benchmark -c user.email=bench@example.invalid \
    -c commit.gpgsign=false commit -qm "Upstream archive at $revision"
mv -T "$staging/tree" "$destination"
