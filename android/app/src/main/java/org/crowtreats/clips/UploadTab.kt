package org.crowtreats.clips

import android.content.Context
import android.graphics.Color
import android.text.format.DateFormat
import android.view.View
import android.widget.Button
import android.widget.LinearLayout
import android.widget.RadioGroup
import android.widget.TextView
import androidx.activity.result.IntentSenderRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import com.google.android.gms.auth.api.identity.AuthorizationRequest
import com.google.android.gms.auth.api.identity.AuthorizationResult
import com.google.android.gms.auth.api.identity.Identity
import com.google.android.gms.common.api.ApiException
import com.google.android.gms.common.api.Scope
import com.google.android.gms.tasks.Tasks
import org.json.JSONArray
import java.io.File
import java.util.Calendar
import java.util.Date

/**
 * Sends the approved clips to the user's own YouTube channel, each private until its time. Google's own sign-in on the
 * phone hands out a short-lived token with permission to upload and nothing else; the app keeps no password or token.
 * Google knows the app by its package name and signing key, registered as an Android client in the Google project.
 */
class UploadTab(private val screen: AppCompatActivity, private val redraw: () -> Unit, private val say: (String) -> Unit) {
    /** An approved clip: key tells whether it has gone already; file cuts it first if need be (off the screen's thread). */
    class Item(val key: String, val title: String, val file: () -> File)

    private val app = screen.applicationContext
    private val prefs = app.getSharedPreferences("youtube", Context.MODE_PRIVATE)
    private val folder = app.filesDir.absolutePath
    private val hourButtons = listOf(R.id.every4 to 4, R.id.every6 to 6, R.id.every8 to 8, R.id.every12 to 12, R.id.every24 to 24)
    private var items = listOf<Item>()
    private var times = listOf<Long>()
    private var planned = ""

    private companion object {
        var hours = 4
        var first = 0L      // seconds since 1970
    }

    private val signing = screen.registerForActivityResult(ActivityResultContracts.StartIntentSenderForResult()) {
        try {
            connected(Identity.getAuthorizationClient(screen).getAuthorizationResultFromIntent(it.data))
        } catch (e: ApiException) {
            failed(e)
        }
    }

    init {
        for ((id, n) in hourButtons) view<Button>(id).setOnClickListener { hours = n; redraw() }
        view<Button>(R.id.connect).setOnClickListener { connect() }
        view<Button>(R.id.firstPost).setOnClickListener { chooseFirst() }
        view<RadioGroup>(R.id.kids).setOnCheckedChangeListener { _, _ -> redraw() }
        view<Button>(R.id.upload).setOnClickListener { upload() }
    }

    private fun <T : View> view(id: Int): T = screen.findViewById(id)

    private fun request(choose: Boolean) = AuthorizationRequest.builder()
        .setRequestedScopes(listOf(Scope("https://www.googleapis.com/auth/youtube.upload")))
        .apply { if (choose) setPrompt(AuthorizationRequest.Prompt.SELECT_ACCOUNT) }.build()

    /** Once connected, the same button picks a different account or channel. */
    private fun connect() {
        Identity.getAuthorizationClient(screen).authorize(request(prefs.getBoolean("connected", false)))
            .addOnSuccessListener {
                if (it.hasResolution()) signing.launch(IntentSenderRequest.Builder(it.pendingIntent!!.intentSender).build())
                else connected(it)
            }
            .addOnFailureListener { failed(it) }
    }

    private fun connected(result: AuthorizationResult) {
        prefs.edit().putBoolean("connected", result.accessToken != null).apply()
        say(app.getString(if (result.accessToken != null) R.string.youtube_connected else R.string.youtube_not_connected))
    }

    private fun failed(e: Exception) {
        val code = (e as? ApiException)?.statusCode
        say(app.getString(R.string.youtube_failed, code?.toString() ?: e.message.orEmpty()))
    }

    private fun chooseFirst() {
        val day = Calendar.getInstance()
        val days = (0 until 60).map { (day.clone() as Calendar).apply { add(Calendar.DAY_OF_YEAR, it) } }
        Dialogs.one(screen, app.getString(R.string.first_post_day), days.map { DateFormat.format("EEE MMM d", it).toString() },
            app.getString(R.string.cancel)) { d ->
            val hourNames = (0..23).map { DateFormat.getTimeFormat(app).format(at(days[d], it)) }
            Dialogs.one(screen, app.getString(R.string.first_post_hour), hourNames, app.getString(R.string.cancel)) { h ->
                first = at(days[d], h).time / 1000
                redraw()
            }
        }
    }

    private fun at(day: Calendar, hour: Int): Date = (day.clone() as Calendar).apply {
        set(Calendar.HOUR_OF_DAY, hour)
        set(Calendar.MINUTE, 0)
        set(Calendar.SECOND, 0)
    }.time

    /** The next full hour that is far enough ahead for the upload to be done first. */
    private fun nextHour() = ((System.currentTimeMillis() + 20 * 60_000) / 3_600_000 + 1) * 3600

    private fun time(seconds: Long) = DateFormat.format("EEE MMM d", Date(seconds * 1000)).toString() + ", " +
        DateFormat.getTimeFormat(app).format(Date(seconds * 1000))

    /** all is every approved clip; those already sent are left out. */
    fun draw(all: List<Item>, busy: Boolean) {
        if (first < System.currentTimeMillis() / 1000 + 20 * 60) first = nextHour()
        for ((id, n) in hourButtons) view<Button>(id).apply {
            setTextColor(Color.parseColor(if (n == hours) "#e8833a" else "#f1e9e2"))
            isSelected = n == hours
        }
        val connected = prefs.getBoolean("connected", false)
        view<Button>(R.id.connect).apply {
            text = app.getString(if (connected) R.string.change_channel else R.string.connect_youtube)
            isEnabled = !busy
        }
        view<Button>(R.id.firstPost).text = app.getString(R.string.first_post, time(first))
        // which are still to go, and when: asked of the engine, which may still be starting
        val wanted = "${all.joinToString { it.key }}|$first|$hours|$busy"
        if (wanted != planned && !busy) {
            planned = wanted
            Thread {
                val engine = Engine.get(app)
                val sent = JSONArray(engine.callAttr("uploaded", folder).toString())
                val gone = (0 until sent.length()).map { sent.getString(it) }.toSet()
                val left = all.filter { it.key !in gone }
                val at = JSONArray(engine.callAttr("upload_times", folder, first, hours, left.size).toString())
                screen.runOnUiThread {
                    items = left
                    times = (0 until at.length()).map { at.getLong(it) }
                    redraw()
                }
            }.start()
        }
        val lines = times.take(3).mapIndexed { i, t -> app.getString(R.string.clip_at, i + 1, time(t)) } +
            listOfNotNull(if (times.size > 3) app.getString(R.string.and_more, times.size - 3) else null)
        view<TextView>(R.id.schedule).text = lines.joinToString("\n")
        view<LinearLayout>(R.id.scheduleBox).visibility = if (all.isEmpty()) View.GONE else View.VISIBLE
        view<Button>(R.id.upload).apply {
            text = app.getString(R.string.upload_clips, items.size)
            isEnabled = !busy && connected && items.isNotEmpty() && view<RadioGroup>(R.id.kids).checkedRadioButtonId != -1
        }
    }

    private fun upload() {
        val going = items
        val at = times
        if (going.isEmpty() || going.size != at.size) return
        val kids = view<RadioGroup>(R.id.kids).checkedRadioButtonId == R.id.kidsYes
        var sent = 0
        Jobs.run(app, app.getString(R.string.uploading), { listener ->
            val client = Identity.getAuthorizationClient(app)
            going.forEachIndexed { i, item ->
                val head = app.getString(R.string.upload_of, i + 1, going.size)
                val tell = Jobs.Listener { d, o, w -> listener.progress(d, o, "$head $w") }
                val file = item.file()
                // asked again for each clip: a token lasts an hour
                val token = Tasks.await(client.authorize(request(false))).accessToken
                    ?: error(app.getString(R.string.youtube_not_connected))
                Engine.get(app).callAttr("upload", token, file.absolutePath, item.title, at[i], kids, folder, item.key, tell)
                sent++
            }
        }) { result ->
            planned = ""
            times = emptyList()
            result.onSuccess { say(app.getString(R.string.uploaded_done, sent)) }
                .onFailure { say(app.getString(R.string.uploaded_some, sent, Jobs.why(it))) }
        }
    }
}
