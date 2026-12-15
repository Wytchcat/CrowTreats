package org.crowtreats.clips

import android.graphics.Color
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.widget.FrameLayout
import android.widget.MediaController
import android.widget.VideoView
import androidx.appcompat.app.AppCompatActivity

/** Plays one suggested stretch of the video, then closes. Back closes it too. It is shown in the tall shape the clip
 *  will have: the whole picture in the middle ("blur", the blurred sides are only approximated by a dark band), or
 *  cut to the middle ("crop"). */
class WatchActivity : AppCompatActivity() {
    private val handler = Handler(Looper.getMainLooper())
    private lateinit var video: VideoView
    private var endMs = 0

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        video = VideoView(this)
        val box = FrameLayout(this)
        box.setBackgroundColor(Color.BLACK)
        val frame = FrameLayout(this)       // the clip's own shape, 9:16, clipped
        frame.setBackgroundColor(Color.rgb(24, 24, 24))
        frame.clipChildren = true
        box.addView(frame, FrameLayout.LayoutParams(1, 1, Gravity.CENTER))
        frame.addView(video, FrameLayout.LayoutParams(1, 1, Gravity.CENTER))
        setContentView(box)
        val shape = intent.getStringExtra("shape") ?: "blur"
        box.post {
            val h = minOf(box.height, box.width * 16 / 9)
            frame.layoutParams = FrameLayout.LayoutParams(h * 9 / 16, h, Gravity.CENTER)
        }
        video.setOnPreparedListener { mp ->
            val w = mp.videoWidth.coerceAtLeast(1); val ht = mp.videoHeight.coerceAtLeast(1)
            frame.post {
                val fw = frame.width; val fh = frame.height
                val cover = shape == "crop"
                val scale = if (cover) maxOf(fw.toFloat() / w, fh.toFloat() / ht) else minOf(fw.toFloat() / w, fh.toFloat() / ht)
                video.layoutParams = FrameLayout.LayoutParams((w * scale).toInt(), (ht * scale).toInt(), Gravity.CENTER)
            }
            video.seekTo((intent.getDoubleExtra("start", 0.0) * 1000).toInt())
            video.start()
            watchForEnd()
        }
        endMs = (intent.getDoubleExtra("end", 0.0) * 1000).toInt()
        video.setMediaController(MediaController(this))
        video.setVideoPath(intent.getStringExtra("path"))
        video.setOnCompletionListener { finish() }
    }

    private fun watchForEnd() {
        handler.postDelayed({
            if (video.currentPosition >= endMs) finish() else watchForEnd()
        }, 200)
    }

    override fun onDestroy() {
        handler.removeCallbacksAndMessages(null)
        super.onDestroy()
    }
}
