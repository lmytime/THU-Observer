#!/bin/sh
# Use the signed python.org universal framework as a private build input.
# Extract the framework without installing anything in /Library.
set -eu
cd "$(dirname "$0")/.."
work="$PWD/gui/build"
runtime="$work/runtime"
prefix="$runtime/Python.framework/Versions/3.14"
archive="$work/python-universal.pkg"
mkdir -p "$runtime"
if [ ! -f "$archive" ]; then
    curl -fLSs --retry 2 https://www.python.org/ftp/python/3.14.4/python-3.14.4-macos11.pkg -o "$archive.part"
    mv "$archive.part" "$archive"
fi
echo "1c5a9b1d0a3f14cf3c38f033232b7ff45efd2eddde5940169f20ef84ec7235b5  $archive" | shasum -a 256 -c -
if [ ! "$runtime/prepared" -nt "$PWD/gui/build-runtime.sh" ]; then
    (
        cd "$runtime"
        /usr/bin/xar -xf "$archive" Python_Framework.pkg Resources/License.rtf
        mkdir -p Python.framework
        /usr/bin/tar xf Python_Framework.pkg/Payload -C Python.framework
        original=/Library/Frameworks/Python.framework/Versions/3.14
        /usr/bin/install_name_tool -change "$original/Python" @loader_path/../Python "$prefix/bin/python3.14"
        /usr/bin/codesign -fs - "$prefix/bin/python3.14"
        launcher="$prefix/Resources/Python.app/Contents/MacOS/Python"
        /usr/bin/install_name_tool -change "$original/Python" @loader_path/../../../../Python "$launcher"
        /usr/bin/codesign -fs - "$launcher"
        cd "$prefix/lib"
        for file in python3.14/lib-dynload/_ssl.*.so python3.14/lib-dynload/_hashlib.*.so python3.14/lib-dynload/_zstd.*.so libssl.3.dylib; do
            relative=@loader_path/../..
            if [ "$file" = libssl.3.dylib ]; then relative=@loader_path; fi
            /usr/bin/install_name_tool -change "$original/lib/libssl.3.dylib" "$relative/libssl.3.dylib" \
                -change "$original/lib/libcrypto.3.dylib" "$relative/libcrypto.3.dylib" \
                -change "$original/lib/libzstd.1.dylib" "$relative/libzstd.1.dylib" "$file"
            /usr/bin/codesign -fs - "$file"
        done
        touch "$runtime/prepared"
    )
fi
# Only pure Python build dependencies and the universal PyInstaller bootloader
# are taken from the project environment.
export PYTHONNOUSERSITE=1
export PYTHONPATH=$(.venv/bin/python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
export PYINSTALLER_CONFIG_DIR="$work/universal-cache"
"$prefix/bin/python3.14" -m PyInstaller --noconfirm --onedir --target-arch universal2 \
    --name lco-engine --paths "$PWD" --specpath "$work" --workpath "$work/universal-freezer" \
    --distpath "$work/universal-frozen" --collect-submodules dns.rdtypes \
    --add-data "$PWD/mac_proxy.py:." --add-data "$PWD/lco_dns.py:." \
    --add-data "$PWD/lco-hosts.txt:." gui/src/helper.py
