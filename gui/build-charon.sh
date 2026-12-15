#!/bin/sh
# Compile the VPN daemon and static GMP for both macOS architectures.
set -eu
cd "$(dirname "$0")"
work="$PWD/build"
export PATH=/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin:/opt/local/bin
export MACOSX_DEPLOYMENT_TARGET=12.0
export CC=/usr/bin/clang
export lt_cv_prog_compiler_c_o=yes
export PYTHON=$(command -v python3)
mkdir -p "$work"

fetch() {
    archive="$work/${1##*/}"
    if [ ! -f "$archive" ]; then
        curl -fLSs --retry 2 "$1" -o "$archive.part"
        mv "$archive.part" "$archive"
    fi
    echo "$2  $archive" | shasum -a 256 -c -
}

if [ "$#" = 0 ]; then
    fetch https://download.strongswan.org/strongswan-6.1.0.tar.bz2 fe6c97481298767213cfc2e9a1da29fdd8018d481ff4cb9cf0283099654f20d4
    fetch https://ftp.gnu.org/gnu/gmp/gmp-6.3.0.tar.xz a3c2b80201b89e68616f4ad30bc66aee4927c3ce50e33929ca819d5c43538898
    for cpu in arm64 x86_64; do
        if [ ! "$work/native-$cpu/charon" -nt "$PWD/build-charon.sh" ]; then
            /bin/sh "$PWD/build-charon.sh" "$cpu"
        fi
    done
    /usr/bin/lipo -create "$work/native-arm64/charon" "$work/native-x86_64/charon" -output "$work/lco-charon"
    /usr/bin/codesign --force --sign - "$work/lco-charon"
    exit
fi

cpu=$1
platform=""
if [ "$(uname -m)" != "$cpu" ]; then
    platform="--host=$cpu-apple-darwin"
fi
export CFLAGS="-arch $cpu -Os -mmacosx-version-min=12.0"
base="$work/native-$cpu"
mkdir -p "$base"
cd "$base"
gmp="$base/gmp-6.3.0"
if [ ! -f "$gmp/.libs/libgmp.a" ]; then
    tar xf "$work/gmp-6.3.0.tar.xz"
    cd "$gmp"
    ./configure $platform --disable-assembly --disable-shared --enable-static
    make -j6
fi
cd "$base"
if [ ! -d strongswan-6.1.0 ]; then
    tar xf "$work/strongswan-6.1.0.tar.bz2"
fi
cd strongswan-6.1.0
export CPPFLAGS="-I$gmp"
export LDFLAGS="-arch $cpu -L$gmp/.libs"
./configure $platform --disable-dependency-tracking --disable-defaults --disable-shared --enable-static --enable-monolithic \
    --prefix=/usr/local/lib/lco-observer --with-piddir=/var/run/lco-observer-app \
    --enable-charon --enable-ikev1 --enable-ikev2 --enable-vici --enable-unity \
    --enable-kernel-pfroute --enable-kernel-pfkey --enable-socket-default \
    --enable-random --enable-nonce --enable-aes --enable-sha1 --enable-sha2 \
    --enable-resolve --enable-md5 --enable-hmac --enable-kdf --enable-gmp --enable-xauth-generic
make -j6
# Keep the plugin registration constructors when linking the static archives.
"$CC" -arch "$cpu" -mmacosx-version-min=12.0 -o "$base/charon" src/charon/charon.o \
    -Wl,-force_load,src/libcharon/.libs/libcharon.a \
    -Wl,-force_load,src/libstrongswan/.libs/libstrongswan.a "$gmp/.libs/libgmp.a" \
    -lm -framework CoreFoundation -framework SystemConfiguration
/usr/bin/strip -x "$base/charon"
