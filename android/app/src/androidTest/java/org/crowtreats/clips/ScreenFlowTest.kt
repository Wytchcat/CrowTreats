package org.crowtreats.clips

import android.content.Intent
import android.net.Uri
import android.view.View
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.Spinner
import android.widget.LinearLayout
import android.widget.TextView
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import org.json.JSONArray

/** The whole screen flow on the device: share a video in, suggest, tick, cut, and the clip is saved. No network. */
@RunWith(AndroidJUnit4::class)
class ScreenFlowTest {
    private val context = InstrumentationRegistry.getInstrumentation().targetContext

    private fun waitFor(sc: ActivityScenario<MainActivity>, what: String, seconds: Int, ready: (MainActivity) -> Boolean) {
        val end = System.currentTimeMillis() + seconds * 1000
        var ok = false
        var status = ""
        while (!ok && System.currentTimeMillis() < end) {
            sc.onActivity {
                ok = ready(it)
                status = it.findViewById<TextView>(R.id.status).text.toString()
            }
            if (!ok) Thread.sleep(300)
        }
        assertTrue("$what (screen says: $status)", ok)
    }

    @Test fun aBatchVideoIsCutOnItsOwn() {
        val video = File(context.cacheDir, "batch-in.mp4")
        val out = File(context.cacheDir, "batch-out")
        out.deleteRecursively()
        val engine = Engine.get(context)
        engine.callAttr("start_job")
        engine.callAttr("make_test_video", video.absolutePath)
        val options = """{"preset":"everything","weights":{},"min_len":20,"max_len":30,"count":5,"spread":false}"""
        val made = JSONArray(engine.callAttr("auto", video.absolutePath, "", options, "blur", out.absolutePath, 2,
            Jobs.Listener { _, _, _ -> }).toString())
        assertEquals("two clips", 2, made.length())
        assertTrue((0 until made.length()).all { File(made.getString(it)).length() > 0 })
        out.deleteRecursively()
    }

    @Test fun sharedVideoIsSuggestedCutAndSaved() {
        val video = File(context.cacheDir, "flow-in.mp4")
        Engine.get(context).callAttr("make_test_video", video.absolutePath)
        val share = Intent(context, MainActivity::class.java).apply {
            action = Intent.ACTION_SEND
            type = "video/mp4"
            putExtra(Intent.EXTRA_STREAM, Uri.fromFile(video))
        }
        var saved: Uri? = null
        ActivityScenario.launch<MainActivity>(share).use { sc ->
            waitFor(sc, "the video is loaded", 60) { it.findViewById<View>(R.id.suggest).visibility == View.VISIBLE }
            waitFor(sc, "the options are filled in", 60) { it.findViewById<Spinner>(R.id.preset).selectedItem == "everything" }
            sc.onActivity {
                it.findViewById<EditText>(R.id.count).setText("3")
                it.findViewById<Button>(R.id.suggest).performClick()
            }
            waitFor(sc, "suggestions are listed", 120) { it.findViewById<LinearLayout>(R.id.list).childCount > 0 && !Jobs.state.running }
            sc.onActivity {
                val list = it.findViewById<LinearLayout>(R.id.list)
                val boxes = (0 until list.childCount).map { i -> list.getChildAt(i).findViewById<CheckBox>(R.id.tick) }
                assertEquals("three asked for", 3, boxes.size)
                assertTrue("the best is ticked to start with", boxes[0].isChecked)
                boxes.drop(1).forEach { b -> b.isChecked = false }
                it.findViewById<Button>(R.id.cut).performClick()
            }
            waitFor(sc, "a clip is saved with a Share button", 300) { it.findViewById<LinearLayout>(R.id.saved).childCount == 1 && !Jobs.state.running }
            sc.onActivity { a ->
                val name = a.findViewById<LinearLayout>(R.id.saved).getChildAt(0).findViewById<TextView>(R.id.name).text.toString()
                context.contentResolver.query(
                    android.provider.MediaStore.Video.Media.EXTERNAL_CONTENT_URI, arrayOf("_id", "_size"),
                    "_display_name=?", arrayOf(name), "date_added DESC",
                )!!.use { c ->
                    assertTrue("$name is in the phone's videos (rows ${c.count}, size ${if (c.moveToFirst()) c.getLong(1) else -1})", c.moveToFirst() && c.getLong(1) > 100_000)
                    saved = Uri.withAppendedPath(android.provider.MediaStore.Video.Media.EXTERNAL_CONTENT_URI, c.getLong(0).toString())
                }
            }
        }
        saved?.let { context.contentResolver.delete(it, null, null) }
        video.delete()
    }
}
