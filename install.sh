#!/bin/sh
# Install grove on macOS or Linux:
#   curl -LsSf https://raw.githubusercontent.com/JoshuaKoeck/grove/main/install.sh | sh
# Uses uv (https://docs.astral.sh/uv), which also fetches Python if you don't have it.
# It downloads grove as a source archive, so installing doesn't run git.
set -eu

SOURCE="${GROVE_SOURCE:-grove @ https://github.com/JoshuaKoeck/grove/archive/refs/heads/main.tar.gz}"

if ! command -v git >/dev/null 2>&1; then
    echo "grove needs git. Install it first, then run this again." >&2
    exit 1
fi

first_git="$(command -v git)"
if ! "$first_git" --version >/dev/null 2>&1; then
    echo "! The first git on your PATH can't run on this machine: $first_git" >&2
    if [ -x /usr/local/git/uninstall.sh ] && [ "$(uname -m)" = "arm64" ]; then
        echo "  It's an old Intel-only git. Remove it with: sudo /usr/local/git/uninstall.sh" >&2
    elif [ "$(uname -s)" = "Darwin" ] && [ "$(uname -m)" = "arm64" ]; then
        echo "  It's probably an Intel-only build. Remove it, or install Rosetta: softwareupdate --install-rosetta" >&2
    else
        echo "  Remove it or fix it." >&2
    fi
    echo "  grove works around it by using the next git on your PATH, so installing carries on." >&2
    echo >&2
fi

if ! command -v uv >/dev/null 2>&1; then
    echo "Installing uv (Python tool installer)…"
    curl -LsSf https://astral.sh/uv/install.sh | sh
    PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
    export PATH
fi

uv tool install --force --refresh-package grove --python ">=3.11" "$SOURCE"
uv tool update-shell >/dev/null 2>&1 || true

echo
echo "✓ grove is installed. Open a new terminal, cd into a git repo and run: grove (it opens in your browser)"
