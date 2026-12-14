plugins {
    id("com.android.application")
    id("com.chaquo.python")
}

android {
    namespace = "org.crowtreats.clips"
    compileSdk = 35

    defaultConfig {
        applicationId = "org.crowtreats.clips"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }     // phones, and the emulator
    }

    // ffmpeg is shipped as native-library files that must be unpacked to be run
    packaging { jniLibs { useLegacyPackaging = true } }
    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

chaquopy {
    defaultConfig {
        version = "3.13"
        pip { install("yt-dlp==2026.12.12") }      // Unlicense; its own dependencies are optional and left out
    }
    sourceSets {
        getByName("main") {
            srcDir("../..")                        // the clip engine is the PC tool's own, not a copy
            include("clips_core.py", "clips_ffmpeg.py", "clips_android.py", "clips_fetch.py")
        }
    }
}

dependencies {
    implementation("io.github.junkfood02.youtubedl-android:ffmpeg:0.18.1")     // GPL v3; only its ffmpeg is used
    implementation("io.github.junkfood02.youtubedl-android:library:0.18.1")    // for the shared libraries ffmpeg needs (libc++, expat, ...)
    implementation("androidx.appcompat:appcompat:1.8.0")
    testImplementation("junit:junit:4.13.2")
    androidTestImplementation("androidx.test:runner:1.7.0")
    androidTestImplementation("androidx.test.ext:junit:1.3.0")
}
