#!/usr/bin/env bash
# Fetch the pinned Rattle source, checked by hash, without running any of it.
# The compiler itself only runs on x86-64 Linux; on other hosts this is still
# useful for reading the language docs and the library's source.
set -euo pipefail
dest=${1:?pass a new directory for the Rattle checkout}
ref=3237c1496bb7566637d2bacf51c67d8c984d4e56
sum=4e5d430bc3da0ac290af65d97899923e08cb2941e95258d198666c8b752446f0
check() { if command -v sha256sum >/dev/null; then sha256sum -c -; else shasum -a 256 -c -; fi; }
mkdir "$dest"
cd "$dest"
curl -fsSL --connect-timeout 15 --max-time 300 --retry 3 \
  "https://codeload.github.com/anthropics/rattle/tar.gz/$ref" -o source.tar.gz
echo "$sum  source.tar.gz" | check
tar xzf source.tar.gz --strip-components=1
rm source.tar.gz
