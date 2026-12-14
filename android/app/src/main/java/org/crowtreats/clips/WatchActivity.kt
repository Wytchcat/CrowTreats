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

/** Plays one suggested stretch of the video, then closes. Back closes it too. */
class WatchActivity : AppCompatActivity() {
    private val handler = Handler(Looper.getMainLooper())
    private lateinit var video: VideoView
    private var endMs = 0

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        video = VideoView(this)
        val box = FrameLayout(this)
        box.setBackgroundColor(Color.BLACK)
        box.addView(video, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT, Gravity.CENTER))
        setContentView(box)
        val start = (intent.getDoubleExtra("start", 0.0) * 1000).toInt()
        endMs = (intent.getDoubleExtra("end", 0.0) * 1000).toInt()
        video.setMediaController(MediaController(this))
        video.setVideoPath(intent.getStringExtra("path"))
        video.setOnPreparedListener {
            video.seekTo(start)
            video.start()
            watchForEnd()
        }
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
