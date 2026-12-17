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
        versionCode = 8
        versionName = "0.3.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        ndk { abiFilters += (findProperty("abis") as String? ?: "arm64-v8a,x86_64").split(",") }     // phones, and the emulator
    }

    // ffmpeg is shipped as native-library files that must be unpacked to be run; they are built by ../ffmpeg/build.sh
    packaging { jniLibs { useLegacyPackaging = true } }
    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("debug")     // installed by hand, not through a store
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
            include("clips_core.py", "clips_ffmpeg.py", "clips_upload.py", "clips_android.py", "clips_fetch.py")
        }
    }
}

dependencies {
    implementation("androidx.appcompat:appcompat:1.8.0")
    implementation("com.google.android.gms:play-services-auth:22.0.0")     // Google sign-in for uploads
    testImplementation("junit:junit:4.13.2")
    androidTestImplementation("androidx.test:runner:1.7.0")
    androidTestImplementation("androidx.test.ext:junit:1.3.0")
}

// without the built ffmpeg the app would install and then fail at the first video
tasks.named("preBuild") {
    doFirst {
        for (abi in listOf("arm64-v8a", "x86_64")) for (name in listOf("libffmpeg.so", "libffprobe.so"))
            require(file("src/main/jniLibs/$abi/$name").isFile) { "Build ffmpeg first: see android/ffmpeg/build.sh" }
    }
}
