#!/usr/bin/env bash
# install.sh — set up AutoDocs venv and install post-commit hook
#
# Usage:
#   ./install.sh                       → create venv + install hook in every repo
#   ./install.sh ~/Projects/pi-dash    → create venv + install in one repo
#   ./install.sh --remove              → remove hook from every repo
#   ./install.sh --remove ~/Projects/pi-dash

set -euo pipefail

TOOLS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOOK_SRC="$TOOLS_DIR/post-commit"
VENV_DIR="$TOOLS_DIR/.venv"
PROJECTS_ROOT="$HOME/Projects"

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m'

usage() {
    echo "Usage:"
    echo "  $0                           Create venv + install hook in all repos"
    echo "  $0 <path/to/repo>            Create venv + install in one repo"
    echo "  $0 --remove                  Remove hook from all repos"
    echo "  $0 --remove <path/to/repo>   Remove hook from one repo"
    exit 1
}

# ── Venv setup ────────────────────────────────────────────────────────────────
setup_venv() {
    # Require python3
    if ! command -v python3 &>/dev/null; then
        echo -e "${RED}✗  python3 not found — install it first.${NC}"
        exit 1
    fi

    # python-requests must be available system-wide so we can bootstrap the venv
    # (on Arch, python-requests is needed for pip to work inside the venv too)
    if ! python3 -c "import venv" 2>/dev/null; then
        echo -e "${RED}✗  python3-venv module not available.${NC}"
        echo    "   On Arch: sudo pacman -S python"
        exit 1
    fi

    if [ -d "$VENV_DIR" ]; then
        echo -e "${GREEN}✓  venv already exists at $VENV_DIR${NC}"
    else
        echo -e "🐍  Creating venv at $VENV_DIR …"
        python3 -m venv "$VENV_DIR"
        echo -e "${GREEN}✓  venv created${NC}"
    fi

    # Install/upgrade requests inside the venv
    echo -e "📦  Installing 'requests' into venv…"
    "$VENV_DIR/bin/pip" install --quiet --upgrade requests
    echo -e "${GREEN}✓  requests installed${NC}"
}

# ── Hook management ───────────────────────────────────────────────────────────
install_hook() {
    local repo="$1"
    local hook="$repo/.git/hooks/post-commit"

    if [ ! -d "$repo/.git" ]; then
        echo -e "${YELLOW}  ⚠  Skipping $(basename "$repo") (not a git repo)${NC}"
        return
    fi

    # Back up any existing hook that isn't ours
    if [ -f "$hook" ] && ! grep -q "AutoDocs" "$hook" 2>/dev/null; then
        mv "$hook" "${hook}.bak"
        echo -e "${YELLOW}  ↩  Backed up existing hook → post-commit.bak${NC}"
    fi

    cp "$HOOK_SRC" "$hook"
    chmod +x "$hook"
    echo -e "${GREEN}  ✓  Hook installed in $(basename "$repo")${NC}"
}

remove_hook() {
    local repo="$1"
    local hook="$repo/.git/hooks/post-commit"

    if [ ! -d "$repo/.git" ]; then
        return
    fi

    if [ -f "$hook" ] && grep -q "AutoDocs" "$hook" 2>/dev/null; then
        rm "$hook"
        if [ -f "${hook}.bak" ]; then
            mv "${hook}.bak" "$hook"
            echo -e "${YELLOW}  ↩  Restored previous hook in $(basename "$repo")${NC}"
        else
            echo -e "${RED}  ✗  Hook removed from $(basename "$repo")${NC}"
        fi
    else
        echo -e "${YELLOW}  ⚠  No AutoDocs hook in $(basename "$repo")${NC}"
    fi
}

# ── Argument parsing ──────────────────────────────────────────────────────────
REMOVE=false
TARGET=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --remove) REMOVE=true; shift ;;
        --help|-h) usage ;;
        *) TARGET="$1"; shift ;;
    esac
done

# ── Main ──────────────────────────────────────────────────────────────────────
if ! $REMOVE; then
    setup_venv
    echo ""
fi

if [ -n "$TARGET" ]; then
    if $REMOVE; then
        remove_hook "$TARGET"
    else
        install_hook "$TARGET"
    fi
else
    echo -e "🔍  Scanning $PROJECTS_ROOT …\n"
    found=0
    while IFS= read -r -d '' gitdir; do
        repo_dir="$(dirname "$gitdir")"
        # Skip the tools directory itself
        [[ "$repo_dir" == "$TOOLS_DIR" ]] && continue
        if $REMOVE; then
            remove_hook "$repo_dir"
        else
            install_hook "$repo_dir"
        fi
        ((found++)) || true
    done < <(find "$PROJECTS_ROOT" -maxdepth 2 -name ".git" -type d -print0)

    if [ "$found" -eq 0 ]; then
        echo -e "${YELLOW}No git repos found under $PROJECTS_ROOT${NC}"
    fi
fi

echo ""
if $REMOVE; then
    echo -e "🗑  AutoDocs hooks removed."
else
    echo -e "🚀  Done. Make a commit in any project to trigger AutoDocs."
    echo -e "    Venv  : $VENV_DIR"
    echo -e "    Log   : ~/.autodocs.log"
fi
