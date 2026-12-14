package org.crowtreats.clips

import android.content.Intent
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import android.widget.TextView
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/** A fake "Share from YouTube": the app must open with the link loaded. */
@RunWith(AndroidJUnit4::class)
class ShareIntentTest {
    @Test fun sharedYouTubeTextShowsTheLink() {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val intent = Intent(ctx, MainActivity::class.java).apply {
            action = Intent.ACTION_SEND
            type = "text/plain"
            putExtra(Intent.EXTRA_TEXT, "A video https://youtu.be/dQw4w9WgXcQ?si=zzz")
        }
        ActivityScenario.launch<MainActivity>(intent).use { sc ->
            sc.onActivity { a ->
                val t = a.findViewById<TextView>(R.id.status).text.toString()
                assertTrue(t, t.contains("https://www.youtube.com/watch?v=dQw4w9WgXcQ"))
            }
        }
    }

    @Test fun sharedOtherTextSaysNoLink() {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val intent = Intent(ctx, MainActivity::class.java).apply {
            action = Intent.ACTION_SEND
            type = "text/plain"
            putExtra(Intent.EXTRA_TEXT, "https://example.com/not-youtube")
        }
        ActivityScenario.launch<MainActivity>(intent).use { sc ->
            sc.onActivity { a ->
                val t = a.findViewById<TextView>(R.id.status).text.toString()
                assertTrue(t, !t.contains("watch?v="))
            }
        }
    }
}
