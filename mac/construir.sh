#!/bin/sh
# Compila Cuanta.app y la instala en ~/Applications.
set -e
cd "$(dirname "$0")"
APP="$HOME/Applications/Cuanta.app"
rm -rf build && mkdir -p build/Cuanta.app/Contents/MacOS build/Cuanta.app/Contents/Resources
swiftc -O -o build/Cuanta.app/Contents/MacOS/Cuanta main.swift -framework AppKit -framework WebKit
cat > build/Cuanta.app/Contents/Info.plist <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Cuanta</string>
<key>CFBundleDisplayName</key><string>Cuanta</string>
<key>CFBundleIdentifier</key><string>local.cuanta.app</string>
<key>CFBundleExecutable</key><string>Cuanta</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>0.8.0</string>
<key>CFBundleIconFile</key><string>Cuanta</string>
<key>LSMinimumSystemVersion</key><string>12.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
<key>CuantaAppDir</key><string>$(cd ../app && pwd)</string>
<key>NSHumanReadableCopyright</key><string>Software de análisis. No constituye asesoramiento financiero.</string>
</dict></plist>
PL
[ -f Cuanta.icns ] && cp Cuanta.icns build/Cuanta.app/Contents/Resources/
codesign --force -s - build/Cuanta.app >/dev/null 2>&1 || true
mkdir -p "$HOME/Applications" && rm -rf "$APP" && cp -R build/Cuanta.app "$APP"
echo "Instalada: $APP"
