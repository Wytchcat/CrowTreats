package org.crowtreats.clips

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

/** The yt-dlp update against a made-up release, no network: a wrong checksum changes nothing, a right one is used. */
@RunWith(AndroidJUnit4::class)
class UpdateTest {
    private fun check(): com.chaquo.python.PyObject {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val app = instrumentation.targetContext
        Engine.get(app)
        val script = File(app.cacheDir, "check/clips_update_check.py").apply { parentFile!!.mkdirs() }
        instrumentation.context.assets.open(script.name).use { from -> script.outputStream().use { from.copyTo(it) } }
        val python = Python.getInstance()
        python.getModule("sys")["path"]!!.callAttr("append", script.parent)
        return python.getModule("clips_update_check")
    }

    @Test fun checksumDecidesAndTheNewOneIsUsed() {
        val report = check().callAttr("run").toString()
        assertEquals("bad refused, 2026.12.12; good True 2099.1.1; again False; reloaded 2099.1.1; damaged 2026.12.12", report)
    }

    @Test fun aStoppedRecordingIsKeptWithPictureAndSound() {
        assertEquals("T (recorded 1).mp4||3|True|True", check().callAttr("recording").toString())
    }

    @Test fun clipsAreMadeFromPiecesOfAVideo() {
        val folder = File(InstrumentationRegistry.getInstrumentation().targetContext.cacheDir, "from-link")
        folder.deleteRecursively()
        folder.mkdirs()
        assertEquals("2 True", check().callAttr("from_link", folder.absolutePath).toString())
        folder.deleteRecursively()
    }

    @Test fun videosAreChosenByNumber() {
        assertEquals("[2, 3]", check().callAttr("numbered").toString())
    }

    @Test fun aStudioDownloadGoesOnlyToGoogle() {
        assertEquals("yes yes no no no no no", check().callAttr("studio").toString())
    }

    @Test fun theSignInFileLastsOneRun() {
        assertEquals("made up False None", check().callAttr("signed").toString())
    }

    @Test fun anUploadIsPrivateTimedAndSentOnce() {
        val folder = File(InstrumentationRegistry.getInstrumentation().targetContext.cacheDir, "sent")
        folder.deleteRecursively()
        folder.mkdirs()
        assertEquals("T (1) private False [\"k\"] [4, 8]", check().callAttr("scheduled", folder.absolutePath).toString())
        folder.deleteRecursively()
    }

    @Test fun aPlaylistGivesOnlyRealVideos() {
        assertEquals("https://www.youtube.com/@someone/videos ['https://www.youtube.com/watch?v=dQw4w9WgXcQ One 61']",
            check().callAttr("lists").toString())
    }
}
