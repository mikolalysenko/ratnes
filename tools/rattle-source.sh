#!/usr/bin/env bash
# Fetch the pinned Rattle source, checked by hash, without running any of it.
# The compiler itself only runs on x86-64 Linux; on other hosts this is still
# useful for reading the language docs and the library's source.
set -euo pipefail
dest=${1:?pass a new directory for the Rattle checkout}
ref=9e57822798fe1ee3dd8db771fc9cd88ac631c053
sum=1efcf79d29bf96876157aa94c540baea0b3912cc041061209afb0f4d8d7137c4
check() { if command -v sha256sum >/dev/null; then sha256sum -c -; else shasum -a 256 -c -; fi; }
mkdir "$dest"
cd "$dest"
curl -fsSL --connect-timeout 15 --max-time 300 --retry 3 \
  "https://codeload.github.com/rattle-foundation/rattle/tar.gz/$ref" -o source.tar.gz
echo "$sum  source.tar.gz" | check
tar xzf source.tar.gz --strip-components=1
rm source.tar.gz
