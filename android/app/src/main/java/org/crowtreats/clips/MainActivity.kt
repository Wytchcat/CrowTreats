package org.crowtreats.clips

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity

/** Empty first screen: shows what was shared to the app (a YouTube link, or a video). Real work comes in later steps. */
class MainActivity : AppCompatActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        show(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        show(intent)
    }

    private fun show(intent: Intent?) {
        val status = findViewById<TextView>(R.id.status)
        if (intent?.action != Intent.ACTION_SEND) return
        val type = intent.type ?: ""
        if (type.startsWith("video/")) {
            @Suppress("DEPRECATION")
            val uri = intent.getParcelableExtra<Uri>(Intent.EXTRA_STREAM)
            status.text = getString(R.string.got_video) + "\n" + uri
            return
        }
        val found = SharedLink.find(intent.getStringExtra(Intent.EXTRA_TEXT))
        status.text = if (found == null) getString(R.string.not_youtube)
        else getString(R.string.got_link) + "\n" + found.url
    }
}
