package org.crowtreats.clips

import android.util.Log
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

/** On the device: the PC's clip engine makes, measures and cuts a test video; yt-dlp loads. No network. */
@RunWith(AndroidJUnit4::class)
class EngineTest {
    private val context = InstrumentationRegistry.getInstrumentation().targetContext

    @Test fun cutsEveryShapeWithAndWithoutCaptions() {
        val work = File(context.cacheDir, "selftest")
        val report = Engine.get(context).callAttr("self_test", work.absolutePath).toString()
        report.lines().forEach { Log.i("ClipsSelfTest", it) }
        work.deleteRecursively()
        assertFalse(report, report.contains("FAILED"))
    }

    @Test fun ytDlpIsThePinnedVersion() {
        assertEquals("2026.12.12", Engine.get(context).callAttr("ytdlp_version").toString())
    }
}
