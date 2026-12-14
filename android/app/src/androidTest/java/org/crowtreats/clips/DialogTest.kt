package org.crowtreats.clips

import android.widget.TextView
import androidx.appcompat.app.AlertDialog
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/** The pop-ups open with the app's colours, No does nothing, and the licences are in the app. */
@RunWith(AndroidJUnit4::class)
class DialogTest {
    private val wait = { InstrumentationRegistry.getInstrumentation().waitForIdleSync() }

    @Test fun askAndLicences() {
        var yes = 0
        var box: AlertDialog? = null
        ActivityScenario.launch(MainActivity::class.java).use { sc ->
            sc.onActivity { box = Dialogs.ask(it, "t", "text", "Yes", "No") { yes++ } }
            wait()
            sc.onActivity { box!!.getButton(AlertDialog.BUTTON_NEGATIVE).performClick() }
            wait()
            assertEquals(0, yes)
            sc.onActivity { box = Dialogs.ask(it, "t", "text", "Yes", "No") { yes++ } }
            wait()
            sc.onActivity {
                assertEquals(0xfff1e9e2.toInt(), box!!.findViewById<TextView>(android.R.id.message)!!.currentTextColor)
                box!!.getButton(AlertDialog.BUTTON_POSITIVE).performClick()
            }
            wait()
            assertEquals(1, yes)
            sc.onActivity { box = Dialogs.licences(it) }
            wait()
            sc.onActivity {
                val text = box!!.findViewById<TextView>(android.R.id.message)!!.text.toString()
                assertTrue(listOf("yt-dlp", "GNU LESSER GENERAL PUBLIC LICENSE", "Apache License").all { w -> w in text })
                box!!.dismiss()
            }
        }
    }
}
