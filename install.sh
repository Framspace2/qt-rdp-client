#!/usr/bin/env bash
#
# Installa RDP Quick Launcher:
#  - copia lo script in ~/.local/bin
#  - crea la voce nel menu di Plasma e l'icona sulla Scrivania
#  - associa i file .rdp al launcher
#
# Uso: bash install.sh   (dalla cartella che contiene rdp-launcher.py)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON=/usr/bin/python3
BIN_DIR="$HOME/.local/bin"
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}"
APPS_DIR="$DATA_DIR/applications"
MIME_DIR="$DATA_DIR/mime"
DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Scrivania")"

# --- Controlli preliminari --------------------------------------------------
if [[ ! -f "$SCRIPT_DIR/rdp-launcher.py" ]]; then
    echo "Errore: rdp-launcher.py non trovato in $SCRIPT_DIR" >&2
    exit 1
fi

missing=()
[[ -x $PYTHON ]] || missing+=("python")
command -v xfreerdp3 >/dev/null || command -v xfreerdp >/dev/null || missing+=("freerdp")
$PYTHON -c "import PySide6" 2>/dev/null || $PYTHON -c "import PyQt6" 2>/dev/null || missing+=("pyside6")

if [[ ${#missing[@]} -gt 0 ]]; then
    echo "Dipendenze mancanti. Installa con:"
    echo "    sudo pacman -S ${missing[*]}"
    exit 1
fi

# --- Script -----------------------------------------------------------------
install -Dm755 "$SCRIPT_DIR/rdp-launcher.py" "$BIN_DIR/rdp-launcher.py"
echo "✓ Script installato in $BIN_DIR/rdp-launcher.py"

# --- Voce di menu e icona sulla Scrivania -----------------------------------
DESKTOP_ENTRY="[Desktop Entry]
Type=Application
Name=RDP Quick Launcher
GenericName=Connessione desktop remoto
Comment=Avvia connessioni RDP da file .rdp con FreeRDP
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
echo "✓ Voce di menu e icona su $DESKTOP_DIR create"

# --- Associazione dei file .rdp ---------------------------------------------
# Il tipo application/x-rdp non esiste nel database di sistema: va definito
mkdir -p "$MIME_DIR/packages"
cat > "$MIME_DIR/packages/rdp-launcher.xml" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="application/x-rdp">
    <comment>Connessione desktop remoto</comment>
    <glob pattern="*.rdp"/>
  </mime-type>
</mime-info>
EOF
update-mime-database "$MIME_DIR"
update-desktop-database "$APPS_DIR" 2>/dev/null || true
xdg-mime default rdp-launcher.desktop application/x-rdp
echo "✓ File .rdp associati al launcher"

echo
echo "Installazione completata!"
echo "Al primo doppio click sull'icona, Plasma potrebbe chiederti di"
echo "confermare che il file è affidabile: clicca su «Continua»."
