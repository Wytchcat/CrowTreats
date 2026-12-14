package org.crowtreats.clips

import android.content.Context
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.File

/** Starts Python and ffmpeg once, and hands out the Python side of the clip engine. Call off the main thread. */
object Engine {
    private var module: PyObject? = null

    @Synchronized
    fun get(context: Context): PyObject {
        module?.let { return it }
        val app = context.applicationContext
        if (!Python.isStarted()) Python.start(AndroidPlatform(app))
        val m = Python.getInstance().getModule("clips_android")
        m.callAttr("setup", app.applicationInfo.nativeLibraryDir, File(app.filesDir, "bin").absolutePath)
        module = m
        return m
    }
}
