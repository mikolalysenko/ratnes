#!/usr/bin/env bash
# Fetch the pinned Rattle source and a prebuilt compiler for it.
# Only for a disposable x86-64 Linux builder. The compiler binary is a
# third-party build of an unaudited preview, so run it and everything it
# produces inside a sandbox (tools/sandbox.sh).
set -euo pipefail
dest=${1:?pass a new directory for the Rattle checkout}
"$(dirname -- "$0")/rattle-source.sh" "$dest"
cd "$dest"
curl -fsSL --connect-timeout 15 --max-time 600 --retry 3 \
  https://github.com/rattle-foundation/rattle/releases/download/v0.1.0-preview.4/rattle-x86_64-linux.tar.xz -o binary.tar.xz
echo '28c8ecdd1abdf68c17d87b962b176458b3c00cf6e19b6eb7bab692b1baa77ef8  binary.tar.xz' | sha256sum -c -
mkdir -p rattle/build/notices
tar xJf binary.tar.xz --strip-components=1 -C rattle/build rattle-x86_64-linux/rattle
tar xJf binary.tar.xz --strip-components=2 -C rattle/build/notices rattle-x86_64-linux/licenses
rm binary.tar.xz
rattle/build/rattle --version
