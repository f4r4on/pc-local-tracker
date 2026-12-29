#!/bin/bash
# Crea "PC Local Tracker para Mac.dmg" (Mac con chip Apple). Se ejecuta en un Mac con las herramientas de Xcode.
# Descarga Python y macmon de sus páginas oficiales y comprueba su huella.
set -euo pipefail
cd "$(dirname "$0")/../.."
AQUI=instalador/mac
VERSION=$(sed -n 's/.*Version = "\([0-9.]*\)".*/\1/p' instalador/Comun.cs | head -1)
TMP=$(mktemp -d); trap 'rm -rf "${TMP:?}"' EXIT
APP="$TMP/dmg/PC Local Tracker.app"; REC="$APP/Contents/Resources"
mkdir -p "$APP/Contents/MacOS" "$REC/macmon"

bajar() {  # url, huella, destino
    curl -fsSL --retry 3 "$1" -o "$3"
    echo "$2  $3" | shasum -a 256 -c - >/dev/null || { echo "La descarga no coincide con su huella: $1"; exit 1; }
}
bajar "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.13.18%2B20261215-aarch64-apple-darwin-install_only_stripped.tar.gz" \
    d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8 "$TMP/python.tgz"
bajar "https://github.com/vladkens/macmon/releases/download/v0.12.3/macmon-v0.12.3-aarch64-apple-darwin.tar.gz" \
    257eb11b388e0c94a62c70951c38cb083b81290deec6ebc3ea4aa103bd1ea94c "$TMP/macmon.tgz"
tar xzf "$TMP/macmon.tgz" -C "$REC/macmon" macmon LICENSE

# Se completa Python aparte y a la app solo se copia lo que el panel usa
tar xzf "$TMP/python.tgz" -C "$TMP"
"$TMP/python/bin/python3.13" -m pip install -q --disable-pip-version-check --no-compile --only-binary :all: -r requirements.txt
mkdir -p "$REC/python/bin" "$REC/python/lib"
cp "$TMP/python/bin/python3.13" "$REC/python/bin/"
cp "$TMP"/python/lib/libpython3.13*.dylib "$REC/python/lib/" 2>/dev/null || true
rsync -a --exclude __pycache__ --exclude /test --exclude /idlelib --exclude /tkinter --exclude /turtledemo --exclude /ensurepip \
    --exclude '/config-*' --exclude '/lib-dynload/_test*' --exclude '/lib-dynload/_tkinter*' --exclude '/lib-dynload/_ctypes_test*' \
    --exclude '/site-packages/pip' --exclude '/site-packages/pip-*' "$TMP/python/lib/python3.13/" "$REC/python/lib/python3.13/"
mkdir "$REC/app"
for f in app/*.py; do case $f in app/windows.py|app/lector_lhm.py) ;; *) cp "$f" "$REC/app/" ;; esac; done
cp app/panel.html "$REC/app/"; echo "$VERSION" > "$REC/app/version.txt"; cp GUIA-MAC.md "$REC/"
cp -R licencias/mac "$REC/licencias"; cp licencias/LEEME.txt "$REC/licencias/"
# -s: sin él, los .pyc guardarían la carpeta (y el nombre de usuario) de quien lo compila
"$REC/python/bin/python3.13" -B -m compileall -q -j 4 -s "$REC" --invalidation-mode unchecked-hash "$REC/app" "$REC/python/lib/python3.13" >/dev/null || true
ls "$REC/app/__pycache__/"recolector*.pyc >/dev/null

mkdir "$TMP/i.iconset"; swiftc -o "$TMP/icono" $AQUI/icono.swift; "$TMP/icono" "$TMP/i.iconset"
iconutil -c icns "$TMP/i.iconset" -o "$REC/icono.icns"
swiftc -O -swift-version 5 -target arm64-apple-macos13.0 -file-prefix-map "$PWD=." -o "$APP/Contents/MacOS/PCLocalTracker" $AQUI/PCLocalTracker.swift
cat > "$APP/Contents/Info.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>io.github.f4r4on.pc-local-tracker</string>
<key>CFBundleName</key><string>PC Local Tracker</string>
<key>CFBundleDisplayName</key><string>PC Local Tracker</string>
<key>CFBundleExecutable</key><string>PCLocalTracker</string>
<key>CFBundleIconFile</key><string>icono</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>$VERSION</string>
<key>CFBundleVersion</key><string>$VERSION</string>
<key>CFBundleDevelopmentRegion</key><string>es</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>LSUIElement</key><true/>
<key>NSDownloadsFolderUsageDescription</key><string>Para mostrar el progreso de las descargas en curso. Solo mira su tamaño.</string>
<key>NSLocalNetworkUsageDescription</key><string>Para medir el ping a tu router y buscar equipos en tu red cuando lo pidas.</string>
</dict></plist>
P
# Firma local (sin cuenta de Apple): los chips Apple no ejecutan nada sin firmar
find "$REC" -type f \( -name '*.so' -o -name '*.dylib' -o -path '*/bin/python3.13' -o -path '*/macmon/macmon' \) -print0 | xargs -0 codesign -f -s - 2>/dev/null
codesign -f -s - "$APP"
codesign --verify --deep --strict "$APP"

ln -s /Applications "$TMP/dmg/Aplicaciones"; cp $AQUI/*.txt "$TMP/dmg/"
cp -R "$REC/licencias" "$TMP/dmg/Licencias"
hdiutil create -quiet -ov -volname "PC Local Tracker" -srcfolder "$TMP/dmg" -format UDZO "PC Local Tracker para Mac.dmg"
echo "Listo: PC Local Tracker para Mac.dmg ($(du -m "PC Local Tracker para Mac.dmg" | cut -f1) MB)"
