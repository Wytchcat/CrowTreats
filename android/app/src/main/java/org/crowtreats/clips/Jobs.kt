package org.crowtreats.clips

import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import androidx.core.content.ContextCompat
import com.chaquo.python.PyException
import java.util.concurrent.Executors

/** One long job at a time (fetch, measure or cut), off the screen's thread, kept alive by JobService. */
object Jobs {
    data class State(val running: Boolean, val what: String, val done: Double, val of: Double)

    /** Python calls this to report progress. */
    fun interface Listener {
        fun progress(done: Double, of: Double, what: String)
    }

    private val worker = Executors.newSingleThreadExecutor()
    private val main = Handler(Looper.getMainLooper())

    @Volatile var state = State(false, "", 0.0, 0.0)
        private set
    var onChange: (() -> Unit)? = null
    /** Result of the last job, handed to the screen once (also after it was closed and opened again). */
    var pending: (() -> Unit)? = null

    private fun publish(s: State) {
        state = s
        main.post { onChange?.invoke() }
    }

    fun <T> run(context: Context, what: String, work: (Listener) -> T, done: (Result<T>) -> Unit) {
        if (state.running) return
        val app = context.applicationContext
        publish(State(true, what, 0.0, 0.0))
        ContextCompat.startForegroundService(app, Intent(app, JobService::class.java))
        worker.execute {
            val result = runCatching {
                Engine.get(app).callAttr("start_job")
                work(Listener { d, o, w -> publish(State(true, w, d, o)) })
            }
            main.post {
                state = State(false, "", 0.0, 0.0)
                if (!Recorder.running) app.stopService(Intent(app, JobService::class.java))
                pending = { done(result) }
                onChange?.invoke()
            }
        }
    }

    fun cancel(context: Context) {
        if (!state.running) return
        publish(state.copy(what = "Cancelling..."))
        Engine.get(context).callAttr("cancel")
    }

    /** The words of a failure, without Python's class name. */
    fun why(e: Throwable): String =
        if (e is PyException) (e.message ?: "").substringAfter("Error: ") else e.message ?: e.javaClass.simpleName
}
