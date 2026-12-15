#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
root=$PWD
work="$root/gui/build"
mkdir -p "$work" "$root/dist"
if [ ! "$work/lco-charon" -nt gui/build-charon.sh ]; then
    env -i HOME="$HOME" PATH="/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin" \
        "$root/gui/build-charon.sh"
fi
"$root/gui/build-runtime.sh"
stage=$(mktemp -d "$work/stage.XXXXXX")
app="$stage/Applications/THU Observer.app"
helper="$stage/Library/PrivilegedHelperTools/org.thu-observer.client"
resources="$app/Contents/Resources"
licenses="$resources/Licenses"
mkdir -p "$app/Contents/MacOS" "$licenses" "$helper" "$work/Observer.iconset"
cp gui/Info.plist "$app/Contents/Info.plist"
/usr/bin/clang -fobjc-arc -Os -arch arm64 -arch x86_64 -mmacosx-version-min=12.0 -framework Cocoa -framework Security \
    gui/src/Observer.m -o "$app/Contents/MacOS/THU Observer"
if [ ! "$work/Observer.icns" -nt gui/src/icon.swift ]; then
    /usr/bin/swift -module-cache-path "$work/swift-cache" gui/src/icon.swift "$work/Observer.iconset"
    /usr/bin/iconutil -c icns "$work/Observer.iconset" -o "$work/Observer.icns"
fi
cp "$work/Observer.icns" "$resources/Observer.icns"
/usr/bin/ditto "$work/universal-frozen/lco-engine" "$helper"
/usr/bin/codesign --force --sign - "$helper/_internal/Python.framework"
cp "$work/lco-charon" "$helper/"
/usr/bin/clang -Os -arch arm64 -arch x86_64 -mmacosx-version-min=12.0 gui/src/session.c -o "$helper/start-session"
/usr/bin/codesign --force --sign - "$helper/start-session"
cp gui/README.md "$resources/"
sp=$(.venv/bin/python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
for name in vici dnspython pyinstaller; do
    cp "$sp"/"$name"-*.dist-info/licenses/* "$licenses/$name.txt"
done
cp "$work/native-arm64/strongswan-6.1.0/COPYING" "$licenses/strongSwan-GPL.txt"
cp "$work/native-arm64/strongswan-6.1.0/LICENSE" "$licenses/strongSwan.txt"
cp "$work/native-arm64/gmp-6.3.0/COPYING.LESSERv3" "$licenses/GMP-LGPL.txt"
cp "$work/native-arm64/gmp-6.3.0/COPYING" "$licenses/GMP.txt"
cp "$work/runtime/Python.framework/Versions/3.14/lib/python3.14/LICENSE.txt" "$licenses/Python.txt"
cp "$(brew --prefix openssl@3)/LICENSE.txt" "$licenses/OpenSSL.txt"
cp "$(brew --prefix zstd)/LICENSE" "$licenses/Zstandard.txt"
cp "$(brew --prefix mpdecimal)/COPYRIGHT.txt" "$licenses/mpdecimal.txt"
mkdir -p "$licenses/XZ"
cp "$(brew --prefix xz)"/COPYING* "$licenses/XZ/"
COPYFILE_DISABLE=1 /usr/bin/tar --exclude __pycache__ -czf "$resources/Sources.tar.gz" \
    lco_vpn.py lco_dns.py vpn_engine.py mac_proxy.py lco-hosts.txt requirements.txt \
    gui/src gui/Info.plist gui/build.sh gui/build-charon.sh gui/build-runtime.sh gui/README.md \
    gui/build/strongswan-6.1.0.tar.bz2 gui/build/gmp-6.3.0.tar.xz -C "$sp" vici
chmod -R go-w "$helper"
/usr/bin/codesign --force --sign - "$app"
/usr/bin/codesign --verify --strict "$app"
for binary in "$app/Contents/MacOS/THU Observer" "$helper/start-session" "$helper/lco-engine" "$helper/lco-charon" "$helper/_internal/Python"; do
    /usr/bin/lipo "$binary" -verify_arch arm64 x86_64
done
"$helper/lco-engine" self-test
cat > "$work/components.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><array><dict>
<key>RootRelativeBundlePath</key><string>Applications/THU Observer.app</string>
<key>BundleIsRelocatable</key><false/><key>BundleHasStrictIdentifier</key><true/>
<key>BundleIsVersionChecked</key><true/><key>BundleOverwriteAction</key><string>upgrade</string>
</dict></array></plist>
PLIST
pkgbuild --component-plist "$work/components.plist" --root "$stage" --ownership recommended --install-location / \
    --identifier org.thu-observer.package --version 0.2.0 "$work/THU-Component.pkg"
cat > "$work/product.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict><key>arch</key><array><string>arm64</string><string>x86_64</string></array><key>os</key><array><string>12.0</string></array></dict></plist>
PLIST
productbuild --product "$work/product.plist" --synthesize --package "$work/THU-Component.pkg" "$work/Distribution.xml"
productbuild --distribution "$work/Distribution.xml" --package-path "$work" "$root/dist/THU-Observer-0.2.0-universal.pkg"
