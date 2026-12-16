#!/bin/sh
# Install grove on macOS or Linux:
#   curl -LsSf https://raw.githubusercontent.com/JoshuaKoeck/grove/main/install.sh | sh
# Uses uv (https://docs.astral.sh/uv), which also fetches Python if you don't have it.
set -eu

SOURCE="${GROVE_SOURCE:-git+https://github.com/JoshuaKoeck/grove}"

if ! command -v git >/dev/null 2>&1; then
    echo "grove needs git. Install it first, then run this again." >&2
    exit 1
fi

if ! command -v uv >/dev/null 2>&1; then
    echo "Installing uv (Python tool installer)…"
    curl -LsSf https://astral.sh/uv/install.sh | sh
    PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
    export PATH
fi

uv tool install --force --python ">=3.11" "$SOURCE"
uv tool update-shell >/dev/null 2>&1 || true

echo
echo "✓ grove is installed. Open a new terminal, cd into a git repo and run: grove"
