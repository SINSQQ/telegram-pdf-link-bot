#!/bin/sh
set -e

DATA_DIR="${DATA_DIR:-/data}"
mkdir -p "$DATA_DIR/files" "$DATA_DIR/tmp"
chown bot:bot "$DATA_DIR" "$DATA_DIR/files" "$DATA_DIR/tmp" 2>/dev/null || true

# Drop to the unprivileged user when the tool exists; a missing setpriv must
# not keep the bot from booting.
if command -v setpriv >/dev/null 2>&1; then
    exec setpriv --reuid=bot --regid=bot --init-groups python -m app.main
fi
exec python -m app.main
