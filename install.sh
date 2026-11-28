#!/usr/bin/env bash
#
# Installs RDP Quick Launcher:
#  - copies the script to ~/.local/bin
#  - creates the Plasma menu entry and the Desktop icon
#  - associates .rdp files with the launcher
#
# Usage: bash install.sh   (from the directory that contains rdp-launcher.py)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON=/usr/bin/python3
BIN_DIR="$HOME/.local/bin"
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}"
APPS_DIR="$DATA_DIR/applications"
MIME_DIR="$DATA_DIR/mime"
DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Scrivania")"

# --- Preliminary checks -----------------------------------------------------
if [[ ! -f "$SCRIPT_DIR/rdp-launcher.py" ]]; then
    echo "Error: rdp-launcher.py not found in $SCRIPT_DIR" >&2
    exit 1
fi

missing=()
[[ -x $PYTHON ]] || missing+=("python")
command -v sdl-freerdp3 >/dev/null || missing+=("freerdp")
command -v secret-tool >/dev/null || missing+=("libsecret")
$PYTHON -c "import PySide6" 2>/dev/null || $PYTHON -c "import PyQt6" 2>/dev/null || missing+=("pyside6")

if [[ ${#missing[@]} -gt 0 ]]; then
    echo "Missing dependencies. Install with:"
    echo "    sudo pacman -S ${missing[*]}"
    exit 1
fi

# --- Script -----------------------------------------------------------------
install -Dm755 "$SCRIPT_DIR/rdp-launcher.py" "$BIN_DIR/rdp-launcher.py"
echo "✓ Script installed to $BIN_DIR/rdp-launcher.py"

# --- Menu entry and Desktop icon --------------------------------------------
DESKTOP_ENTRY="[Desktop Entry]
Type=Application
Name=RDP Quick Launcher
GenericName=Remote desktop connection
Comment=Launch RDP connections from .rdp files with FreeRDP
Exec=$PYTHON \"$BIN_DIR/rdp-launcher.py\" %f
Icon=krdc
Terminal=false
Categories=Network;RemoteAccess;Qt;
MimeType=application/x-rdp;
Keywords=rdp;remote;desktop;freerdp;
"
mkdir -p "$APPS_DIR" "$DESKTOP_DIR"
printf '%s' "$DESKTOP_ENTRY" > "$APPS_DIR/rdp-launcher.desktop"
printf '%s' "$DESKTOP_ENTRY" > "$DESKTOP_DIR/rdp-launcher.desktop"
chmod +x "$DESKTOP_DIR/rdp-launcher.desktop"
echo "✓ Menu entry and icon on $DESKTOP_DIR created"

# --- .rdp file association -------------------------------------------------
# The application/x-rdp type does not exist in the system database: define it
mkdir -p "$MIME_DIR/packages"
cat > "$MIME_DIR/packages/rdp-launcher.xml" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="application/x-rdp">
    <comment>Remote desktop connection</comment>
    <glob pattern="*.rdp"/>
  </mime-type>
</mime-info>
EOF
update-mime-database "$MIME_DIR"
update-desktop-database "$APPS_DIR" 2>/dev/null || true
xdg-mime default rdp-launcher.desktop application/x-rdp
echo "✓ .rdp files associated with the launcher"

echo
echo "Installation complete!"
echo "On the first double-click on the icon, Plasma may ask you to"
echo "confirm that the file is trusted: click \"Continue\"."
