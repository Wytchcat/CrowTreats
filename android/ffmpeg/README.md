# The app's ffmpeg

LGPL only, built from unchanged official source. `build.sh` needs the Android NDK r28 and, in one folder, the archives
listed in `sources.sha256` (it checks them and downloads nothing):

| Archive | From |
|---|---|
| ffmpeg-8.1.4.tar.xz | https://ffmpeg.org/releases/ |
| freetype-2.14.3.tar.xz | https://download.savannah.gnu.org/releases/freetype/ |
| fribidi-1.0.18.tar.xz | https://github.com/fribidi/fribidi/releases/tag/v1.0.18 |
| harfbuzz-15.2.0.tar.xz | https://github.com/harfbuzz/harfbuzz/releases/tag/15.2.0 |
| libass-0.17.5.tar.xz | https://github.com/libass/libass/releases/tag/0.17.5 |

    NDK=/c/path/android-ndk-r28 SRC=/c/path/archives sh build.sh

It writes `libffmpeg.so` and `libffprobe.so` for arm64 phones and the x86_64 emulator into `app/src/main/jniLibs`
(not kept in git; the app's build stops if they are missing). The emulator build has no assembly, so it is slower.

Whoever hands out the APK must hand out these five archives with it, or offer them (the app's Licences screen does).
