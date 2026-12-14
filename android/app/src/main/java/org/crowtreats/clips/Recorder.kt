package org.crowtreats.clips

import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import androidx.core.content.ContextCompat
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import java.io.File
import kotlin.concurrent.thread

/** A live stream being recorded, on its own thread so clips can still be cut meanwhile. Kept alive by JobService. */
object Recorder {
    private val main = Handler(Looper.getMainLooper())

    @Volatile var running = false
        private set
    @Volatile var stopping = false
        private set
    @Volatile var bytes = 0L
        private set
    /** The folder of the recording's parts. */
    @Volatile var work: String? = null
        private set
    var onChange: (() -> Unit)? = null
    /** The finished recording, handed to the screen once. */
    var pending: Result<String>? = null
    private var module: PyObject? = null

    private fun changed() {
        main.post { onChange?.invoke() }
    }

    fun start(context: Context, url: String, folder: File, cookies: String) {
        if (running) return
        val app = context.applicationContext
        running = true
        stopping = false
        bytes = 0
        ContextCompat.startForegroundService(app, Intent(app, JobService::class.java))
        thread {
            val result = runCatching {
                Engine.get(app)
                val fetch = Python.getInstance().getModule("clips_fetch")
                val parts = fetch.callAttr("live_folder", url, folder.absolutePath).toString()
                module = fetch
                work = parts
                changed()
                fetch.callAttr("record", url, parts, Jobs.Listener { done, _, _ ->
                    bytes = done.toLong()
                    changed()
                }, cookies).toString()
            }
            main.post {
                running = false
                work = null
                module = null
                if (!Jobs.state.running) app.stopService(Intent(app, JobService::class.java))
                pending = result
                onChange?.invoke()
            }
        }
    }

    fun stop() {
        val fetch = module ?: return
        stopping = true
        fetch.callAttr("stop_recording")
        changed()
    }
}
