#!/bin/sh
# Builds the app's ffmpeg and ffprobe from source, LGPL only, as two self-contained programs per processor type.
# Run from Git Bash on Windows:   NDK=/c/path/android-ndk-r28 SRC=/c/path/folder-with-the-archives sh build.sh [abi...]
# The archives are the ones named in sources.sha256 (checked here; nothing is downloaded). Output: ../app/src/main/jniLibs.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
: "${NDK:?set NDK to the Android NDK folder (r28)}" "${SRC:?set SRC to the folder holding the source archives}"
WORK=${WORK:-$SRC/build}
API=26
ABIS=${*:-"arm64-v8a x86_64"}
(cd "$SRC" && sha256sum -c "$HERE/sources.sha256")
# ffmpeg makes one small helper for the computer doing the build. With no compiler for it (a plain Windows PC), its
# configure checks use the Android one and bin2c.py does the helper's job.
NOHOSTCC=
command -v gcc >/dev/null 2>&1 || command -v cc >/dev/null 2>&1 || NOHOSTCC=1

HOST=$(ls "$NDK/toolchains/llvm/prebuilt")
TC=$NDK/toolchains/llvm/prebuilt/$HOST/bin
# the NDK brings make; nothing is installed. A C: path cannot sit in PATH, so it is turned into a /c/ one
MAKEDIR=$NDK/prebuilt/$HOST/bin
command -v cygpath >/dev/null 2>&1 && MAKEDIR=$(cygpath -u "$MAKEDIR")
PATH=$MAKEDIR:$PATH; export PATH
# make calls a shell by its full path: on Windows that must be the short form, without the space in "Program Files"
SH=sh
command -v cygpath >/dev/null 2>&1 && SH=$(cygpath -ms "$(command -v sh)")
# Windows paths the NDK's own programs understand
win() { if command -v cygpath >/dev/null 2>&1; then cygpath -m "$1"; else printf '%s' "$1"; fi; }
JOBS=${JOBS:-$(nproc)}

for ABI in $ABIS; do
    case $ABI in
        arm64-v8a) TRIPLE=aarch64-linux-android ARCH=aarch64 ASM= ;;
        x86_64)    TRIPLE=x86_64-linux-android  ARCH=x86_64  ASM=--disable-asm ;;      # the emulator only; needs no nasm
        *) echo "unknown processor type $ABI" >&2; exit 1 ;;
    esac
    B=$WORK/$ABI
    P=$(win "$B")/out
    for try in 1 2 3 4 5; do rm -rf "$B" 2>/dev/null && break; sleep 5; done      # a virus scanner can hold a file for a moment
    [ ! -e "$B" ] || { echo "could not clear $B" >&2; exit 1; }
    mkdir -p "$B/out/lib/pkgconfig" "$B/out/include"
    CLANG="$(win "$TC")/clang --target=$TRIPLE$API"
    export CC="$CLANG" CXX="$(win "$TC")/clang++ --target=$TRIPLE$API" AR="$(win "$TC")/llvm-ar" \
        RANLIB="$(win "$TC")/llvm-ranlib" STRIP="$(win "$TC")/llvm-strip" NM="$(win "$TC")/llvm-nm" CFLAGS="-O2 -fPIC"
    # a tiny pkg-config: the only packages asked about are the ones built here
    cat > "$B/pkg-config" <<EOF
#!/bin/sh
out=; mods=; want=
for a in \$*; do      # a name and its wanted version can come as one argument
  case \$a in
    --version) echo 0.29; exit 0 ;;
    --modversion) want=Version ;;
    --cflags*) want="\$want Cflags" ;;
    --libs*) want="\$want Libs Libs.private" ;;
    --variable=*|--*) ;;
    *[\<\>=]*|[0-9]*) ;;
    *) mods="\$mods \$a" ;;
  esac
done
for m in \$mods; do
  pc="$(win "$B")/out/lib/pkgconfig/\$m.pc"; [ -f "\$pc" ] || exit 1
  for f in \$want; do
    v=\$(sed -n "s/^\$f: *//p" "\$pc")
    v=\$(printf '%s' "\$v" | sed -e "s|\\\${prefix}|$P|g" -e "s|\\\${exec_prefix}|$P|g" -e "s|\\\${libdir}|$P/lib|g" -e "s|\\\${includedir}|$P/include|g")
    printf '%s ' "\$v"
  done
done
echo
EOF
    chmod +x "$B/pkg-config"
    export PKG_CONFIG="$B/pkg-config" MAKE=make
    cd "$B"
    for a in "$SRC"/*.tar.xz; do
        case $a in
            *harfbuzz*) tar -xf "$a" --exclude="*/test/*" --exclude="*/docs/*" --exclude="*/perf/*" ;;      # only src/ is built
            *) tar -xf "$a" ;;
        esac
    done

    echo "== $ABI: FreeType"
    cd "$B"/freetype-*
    mkdir obj
    for f in src/autofit/autofit.c src/base/ftbase.c src/base/ftbbox.c src/base/ftbitmap.c src/base/ftdebug.c src/base/ftglyph.c \
             src/base/ftinit.c src/base/ftmm.c src/base/ftstroke.c src/base/ftsynth.c src/base/ftsystem.c src/base/fttype1.c src/cff/cff.c \
             src/cid/type1cid.c src/psaux/psaux.c src/pshinter/pshinter.c src/psnames/psnames.c src/raster/raster.c \
             src/sfnt/sfnt.c src/smooth/smooth.c src/truetype/truetype.c src/type1/type1.c src/type42/type42.c src/sdf/sdf.c \
             src/svg/svg.c src/bdf/bdf.c src/pcf/pcf.c src/pfr/pfr.c src/winfonts/winfnt.c src/gzip/ftgzip.c src/lzw/ftlzw.c; do
        $CC $CFLAGS -DFT2_BUILD_LIBRARY -Iinclude -c "$f" -o "obj/$(basename "$f" .c).o"
    done
    "$AR" rcs "$B/out/lib/libfreetype.a" obj/*.o
    cp -r include/* "$B/out/include/"
    printf 'Version: 26.5.20\nLibs: -L%s/lib -lfreetype\nCflags: -I%s/include\n' "$P" "$P" > "$B/out/lib/pkgconfig/freetype2.pc"

    echo "== $ABI: HarfBuzz"
    cd "$B"/harfbuzz-*
    $CXX $CFLAGS -std=c++17 -fno-exceptions -fno-rtti -DHAVE_FREETYPE -DHAVE_PTHREAD -I"$P/include" -c src/harfbuzz.cc -o hb.o
    "$AR" rcs "$B/out/lib/libharfbuzz.a" hb.o
    mkdir -p "$B/out/include/harfbuzz"
    cp src/*.h "$B/out/include/harfbuzz/"
    V=$(sed -n 's/^#define HB_VERSION_STRING "\(.*\)"/\1/p' src/hb-version.h)
    printf 'Version: %s\nLibs: -L%s/lib -lharfbuzz -lfreetype -lc++_static -lc++abi -lm\nCflags: -I%s/include/harfbuzz -I%s/include\n' \
        "$V" "$P" "$P" "$P" > "$B/out/lib/pkgconfig/harfbuzz.pc"

    echo "== $ABI: FriBidi"
    # its release archive carries the generated tables, so it needs no tools run on this computer: compile the library
    cd "$B"/fribidi-*
    V=$(sed -n 's/^AC_INIT(\[[^]]*\], *\[\([0-9.]*\)\].*/\1/p' configure.ac)
    [ -n "$V" ] || V=1.0.18
    MAJ=${V%%.*}; REST=${V#*.}; MIN=${REST%%.*}; MIC=${REST#*.}
    sed -e "s/@PACKAGE@/fribidi/; s/@PACKAGE_NAME@/GNU FriBidi/; s/@PACKAGE_BUGREPORT@//; s/@FRIBIDI_VERSION@/$V/" \
        -e "s/@FRIBIDI_MAJOR_VERSION@/$MAJ/; s/@FRIBIDI_MINOR_VERSION@/$MIN/; s/@FRIBIDI_MICRO_VERSION@/$MIC/" \
        -e "s/@FRIBIDI_INTERFACE_VERSION@/4/g; s/@SIZEOF_INT@/4/; s/@FRIBIDI_MSVC_BUILD_PLACEHOLDER@//" \
        lib/fribidi-config.h.in > lib/fribidi-config.h
    mkdir obj
    for f in lib/*.c; do
        $CC $CFLAGS -DHAVE_STDLIB_H=1 -DHAVE_STRING_H=1 -DHAVE_STRINGS_H=1 -DHAVE_MEMSET=1 -DHAVE_MEMMOVE=1 -DHAVE_STRDUP=1 \
            -DSTDC_HEADERS=1 -DHAVE_STRINGIZE=1 -DFRIBIDI_LIB_STATIC -Ilib -c "$f" -o "obj/$(basename "$f" .c).o"
    done
    "$AR" rcs "$B/out/lib/libfribidi.a" obj/*.o
    mkdir -p "$B/out/include/fribidi"
    cp lib/*.h "$B/out/include/fribidi/"
    printf 'Version: %s\nLibs: -L%s/lib -lfribidi\nCflags: -I%s/include/fribidi -DFRIBIDI_LIB_STATIC\n' "$V" "$P" "$P" > "$B/out/lib/pkgconfig/fribidi.pc"

    echo "== $ABI: libass"
    cd "$B"/libass-*
    ./configure --host="$TRIPLE" --prefix="$P" --enable-static --disable-shared --disable-fontconfig \
        --disable-require-system-font-provider --disable-libunibreak --disable-asm --disable-dependency-tracking > configure.out
    make -s SHELL="$SH" -j"$JOBS"
    make -s SHELL="$SH" install

    echo "== $ABI: FFmpeg"
    cd "$B"/ffmpeg-*
    mkdir -p "$B/tmp"; export TMPDIR="$B/tmp"      # configure cannot use a temporary folder written with backslashes
    set --
    [ -z "$NOHOSTCC" ] || set -- --host-cc="$CC" --host-ld="$CC"
    ./configure "$@" --prefix="$P" --enable-cross-compile --target-os=android --arch="$ARCH" $ASM \
        --cc="$CC" --cxx="$CXX" --ar="$AR" --nm="$NM" --ranlib="$RANLIB" --strip="$STRIP" \
        --pkg-config="$B/pkg-config" --pkg-config-flags=--static \
        --enable-static --disable-shared --disable-doc --disable-debug --disable-network --disable-ffplay \
        --disable-indevs --enable-indev=lavfi --disable-outdevs \
        --disable-autodetect --enable-zlib --enable-jni --enable-mediacodec \
        --enable-libass --enable-libfreetype --enable-libharfbuzz --enable-libfribidi \
        --extra-cflags="-I$P/include" --extra-ldflags="-L$P/lib -static-libstdc++ -Wl,-z,max-page-size=16384" \
        --extra-libs="-lc++_static -lc++abi -lm" > configure.out
    # Windows cannot take the long list of object files on a command line, so make writes it to the file itself
    sed -i 's/\$(Q)echo \$^ > \$@\.objs/$(file >$@.objs,$^)/' ffbuild/library.mak
    grep -q "^License: LGPL" configure.out || { grep "^License" configure.out; echo "not an LGPL build" >&2; exit 1; }
    if [ -n "$NOHOSTCC" ]; then
        PY=$(command -v python || command -v python3)
        command -v cygpath >/dev/null 2>&1 && PY=$(cygpath -ms "$PY")
        make -s SHELL="$SH" -j"$JOBS" BIN2C="$PY $(win "$HERE")/bin2c.py" BIN2CEXE=
    else
        make -s SHELL="$SH" -j"$JOBS"
    fi
    OUT=$HERE/../app/src/main/jniLibs/$ABI
    mkdir -p "$OUT"
    for n in ffmpeg ffprobe; do
        cp "$n" "$OUT/lib$n.so"
        "$STRIP" "$OUT/lib$n.so"
    done
    "$(command -v python || command -v python3)" "$(win "$HERE")/scrub.py" "$(win "$OUT")/libffmpeg.so" "$(win "$OUT")/libffprobe.so"
    grep -E "^License" configure.out
    ls -l "$OUT"
done
echo done
