package org.crowtreats.clips

import android.content.Context
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import com.yausername.ffmpeg.FFmpeg
import com.yausername.youtubedl_android.YoutubeDL
import java.io.File

/** Starts Python and ffmpeg once, and hands out the Python side of the clip engine. Call off the main thread. */
object Engine {
    private var module: PyObject? = null

    @Synchronized
    fun get(context: Context): PyObject {
        module?.let { return it }
        val app = context.applicationContext
        YoutubeDL.getInstance().init(app)       // unpacks the shared libraries ffmpeg also needs (libc++, expat, ...)
        FFmpeg.getInstance().init(app)          // unpacks ffmpeg's own libraries on first use
        if (!Python.isStarted()) Python.start(AndroidPlatform(app))
        val packages = File(app.noBackupFilesDir, "youtubedl-android/packages")
        val libs = listOf("ffmpeg", "python").joinToString(":") { File(packages, "$it/usr/lib").absolutePath }
        val m = Python.getInstance().getModule("clips_android")
        m.callAttr("setup", app.applicationInfo.nativeLibraryDir, libs, File(app.filesDir, "bin").absolutePath)
        module = m
        return m
    }
}
