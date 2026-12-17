package org.crowtreats.clips

import android.Manifest
import android.content.ClipboardManager
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.ColorStateList
import android.graphics.Bitmap
import android.graphics.Color
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.provider.OpenableColumns
import android.view.View
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.ImageView
import android.widget.RadioButton
import android.widget.RadioGroup
import android.widget.ScrollView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.Spinner
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/** Three tabs: get one video (on the phone, or from a link), review its suggested clips, save and share the approved. */
class MainActivity : AppCompatActivity() {
    /** One clip to look at: a stretch of the loaded video, or a file already cut from a link. */
    private class Clip(var start: Double, var end: Double, val why: String, var flashing: Boolean, val file: File? = null)

    /** A video of a channel or playlist. */
    private class Listed(val url: String, val title: String, val seconds: Int)

    /** What is loaded now. Kept outside the screen so turning the phone or leaving the app loses nothing. */
    private object Work {
        var video: File? = null
        var subs = ""
        var hints = ""
        var chat = ""
        var title = ""
        var clips = listOf<Clip>()
        var at = 0
        val approved = sortedSetOf<Int>()
        val skipped = sortedSetOf<Int>()
        var saved = listOf<Pair<String, Uri>>()
        var listed = listOf<Listed>()
        var picked = -1
        var cookies = ""      // of a signed-in channel list, until its one video is fetched
        var message = ""
        var moreOpen = false
        var trimOpen = false
        var tab = 0
        var wantSuggest = false
        var thumbOf = ""
        var thumb: Bitmap? = null
    }

    private enum class FileKind { SUBS, HINTS, CHAT, WEIGHTS }
    private var fileWanted = FileKind.SUBS
    private val GB_PER_HOUR = mapOf("1080p" to 2, "720p" to 1, "best" to 6)     // rough, for the warning before a batch
    private val tabs = listOf(R.id.tabGet, R.id.tabReview, R.id.tabUpload)
    private val panels = listOf(R.id.getPanel, R.id.reviewPanel, R.id.uploadPanel)
    private val shapes = listOf("blur", "crop", "stack")
    private val qualities = listOf("1080p", "720p", "best")

    private val pickVideo = registerForActivityResult(ActivityResultContracts.GetContent()) { if (it != null) useVideo(it) }
    private val pickFile = registerForActivityResult(ActivityResultContracts.GetContent()) { if (it != null) useFile(it) }
    private val signingIn = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        if (it.resultCode == RESULT_OK && SignIn.ready()) fetch()
        else {
            Work.message = getString(R.string.sign_in_first)
            draw()
        }
    }
    private val inStudio = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        val offer = SignIn.takeOffer()
        if (offer == null) {
            Work.message = getString(R.string.studio_none)
            draw()
        } else fromStudio(offer)
    }
    private val askNotify = registerForActivityResult(ActivityResultContracts.RequestPermission()) { }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        spinner(R.id.quality, qualities)
        spinner(R.id.shape, listOf(getString(R.string.shape_blur), getString(R.string.shape_crop), getString(R.string.shape_stack)))
        button(R.id.fetch) { fetch() }
        button(R.id.paste) { paste() }
        findViewById<CheckBox>(R.id.onlyClips).setOnClickListener { draw() }
        button(R.id.pick) { pickVideo.launch("video/*") }
        button(R.id.fetched) { fetched() }
        button(R.id.studio) { inStudio.launch(Intent(this, SignInActivity::class.java).putExtra(SignInActivity.STUDIO, true)) }
        button(R.id.stopRecording) { Recorder.stop() }
        button(R.id.soFar) { useSoFar() }
        button(R.id.suggest) { suggest() }
        button(R.id.cut) { cut() }
        button(R.id.cancel) { Jobs.cancel(this) }
        button(R.id.licences) { Dialogs.licences(this) }
        button(R.id.update) { offerUpdate() }
        button(R.id.moreButton) { Work.moreOpen = !Work.moreOpen; draw() }
        button(R.id.subsFile) { choose(FileKind.SUBS) }
        button(R.id.hintsFile) { choose(FileKind.HINTS) }
        button(R.id.chatFile) { choose(FileKind.CHAT) }
        button(R.id.weightsFile) { choose(FileKind.WEIGHTS) }
        for ((i, id) in tabs.withIndex()) button(id) { show(i) }
        button(R.id.fewer) { step(-1) }
        button(R.id.more) { step(1) }
        button(R.id.getPicked) { getPicked() }
        button(R.id.listBack) { Work.listed = emptyList(); Work.cookies = ""; draw() }
        button(R.id.previous) { move(Work.at - 1) }
        button(R.id.next) { move(Work.at + 1) }
        button(R.id.watch) { watchClip() }
        button(R.id.skip) { skip() }
        button(R.id.approve) { approve() }
        button(R.id.trim) { Work.trimOpen = !Work.trimOpen; draw() }
        button(R.id.startEarlier) { trim(-1, 0) }
        button(R.id.startLater) { trim(1, 0) }
        button(R.id.endEarlier) { trim(0, -1) }
        button(R.id.endLater) { trim(0, 1) }
        options = Options(this)
        uploads = UploadTab(this, ::draw) { Work.message = it; draw() }
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) askNotify.launch(Manifest.permission.POST_NOTIFICATIONS)
        if (savedInstanceState == null) take(intent)
        options.onReady = { draw() }
        draw()
    }

    private lateinit var options: Options
    private lateinit var uploads: UploadTab

    private fun choose(kind: FileKind) {
        fileWanted = kind
        pickFile.launch("*/*")
    }

    /** A subtitle, hint, chat or weights file: copied into the app, as the engine reads real files. */
    private fun useFile(uri: Uri) {
        val kind = fileWanted
        val app = applicationContext
        var name = kind.name.lowercase()
        runCatching {
            app.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use {
                if (it.moveToFirst() && !it.isNull(0)) name = it.getString(0)
            }
        }
        val to = File(File(app.filesDir, "inputs").apply { mkdirs() }, kind.name.lowercase() + "_" + safeName(name))
        Jobs.run(app, getString(R.string.opening), { _ ->
            app.contentResolver.openInputStream(uri)!!.use { from -> to.outputStream().use { out -> copyAtMost(from, out, 50_000_000) } }
            if (kind == FileKind.WEIGHTS) Engine.get(app).callAttr("read_weights", to.absolutePath).toString() else to.absolutePath
        }) { result ->
            result.onSuccess {
                when (kind) {
                    FileKind.SUBS -> Work.subs = it
                    FileKind.HINTS -> Work.hints = it
                    FileKind.CHAT -> Work.chat = it
                    FileKind.WEIGHTS -> options.setWeights(JSONObject(it))
                }
                Work.message = getString(R.string.file_read, name)
            }.onFailure { Work.message = Jobs.why(it) }
        }
    }

    private fun copyAtMost(from: java.io.InputStream, to: java.io.OutputStream, limit: Long) {
        val buf = ByteArray(65536)
        var done = 0L
        while (done < limit) {
            val n = from.read(buf)
            if (n < 0) break
            to.write(buf, 0, n)
            done += n
        }
    }

    private fun safeName(name: String) = name.replace(Regex("[^\\w .()\\[\\]-]"), "_").takeLast(80)

    override fun onStart() {
        super.onStart()
        Jobs.onChange = { draw() }
        Recorder.onChange = { draw() }
        draw()
    }

    override fun onStop() {
        Jobs.onChange = null
        Recorder.onChange = null
        super.onStop()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        take(intent)
        draw()
    }

    /** Something shared to the app: a YouTube link (as text) or a video. */
    private fun take(intent: Intent?) {
        if (intent?.action != Intent.ACTION_SEND) return
        if ((intent.type ?: "").startsWith("video/")) {
            @Suppress("DEPRECATION")
            val uri = intent.getParcelableExtra<Uri>(Intent.EXTRA_STREAM)
            if (uri != null) useVideo(uri)
            return
        }
        val found = SharedLink.find(intent.getStringExtra(Intent.EXTRA_TEXT))
        val link = findViewById<EditText>(R.id.link)
        Work.tab = 0
        Work.listed = emptyList()
        when {
            found == null -> Work.message = getString(R.string.not_youtube)
            else -> {
                link.setText(found.url)
                Work.message = getString(R.string.got_link)
            }
        }
    }

    private fun fetch() {
        val found = SharedLink.find(findViewById<EditText>(R.id.link).text.toString().trim())
        if (found == null) {
            Work.message = getString(R.string.not_youtube)
            draw()
            return
        }
        val signed = findViewById<CheckBox>(R.id.signIn).isChecked
        if (signed && !SignIn.ready()) {
            signingIn.launch(Intent(this, SignInActivity::class.java))
            return
        }
        // the sign-in is taken for this fetch alone: it lives only as long as the steps below hold it
        val cookies = SignIn.take().takeIf { signed }.orEmpty()
        if (found.kind == SharedLink.Kind.LIST) {
            if (channel.matches(found.url)) {
                val parts = listOf(R.string.part_videos, R.string.part_streams, R.string.part_shorts).map { getString(it) }
                Dialogs.one(this, getString(R.string.channel_part), parts, getString(R.string.cancel)) { i ->
                    listVideos(found.url + "/" + listOf("videos", "streams", "shorts")[i], cookies)
                }
            } else listVideos(found.url, cookies)
            return
        }
        get(found.url, cookies)
    }

    private fun get(url: String, cookies: String) {
        val quality = qualities[findViewById<Spinner>(R.id.quality).selectedItemPosition]
        val app = applicationContext
        if (onlyClips()) {
            withBattery { clipsOnly(url, quality, cookies) }
            return
        }
        Jobs.run(app, getString(R.string.looking_up), { _ -> fetcher(app).callAttr("look", url, quality, cookies).toString() }) { result ->
            result.onSuccess { offer(url, quality, JSONObject(it), cookies) }.onFailure { Work.message = Jobs.why(it) }
        }
    }

    private fun paste() {
        val text = getSystemService(ClipboardManager::class.java).primaryClip?.getItemAt(0)?.coerceToText(this)?.toString().orEmpty()
        findViewById<EditText>(R.id.link).setText(SharedLink.find(text)?.url ?: text)
    }

    /** A channel link that does not say which of its pages. */
    private val channel = Regex("""https://www\.youtube\.com/(@[^/]+|(channel|c|user)/[^/]+)""")

    private fun listVideos(url: String, cookies: String) {
        val app = applicationContext
        Jobs.run(app, getString(R.string.looking_up), { _ -> fetcher(app).callAttr("listing", url, cookies).toString() }) { result ->
            result.onSuccess {
                val a = JSONArray(it)
                Work.listed = (0 until a.length()).map { i -> a.getJSONObject(i).let { v -> Listed(v.getString("url"), v.getString("title"), v.getInt("seconds")) } }
                Work.picked = -1
                Work.cookies = cookies
                Work.message = ""
            }.onFailure { Work.message = Jobs.why(it) }
        }
    }

    private fun getPicked() {
        val video = Work.listed.getOrNull(Work.picked)
        if (video == null) {
            Work.message = getString(R.string.pick_first)
            draw()
            return
        }
        val cookies = Work.cookies
        Work.listed = emptyList()
        Work.cookies = ""
        draw()
        get(video.url, cookies)
    }

    private fun onlyClips() = findViewById<CheckBox>(R.id.onlyClips).isChecked

    private fun count() = findViewById<EditText>(R.id.count).text.toString().toIntOrNull()?.coerceIn(1, 50) ?: 5

    private fun step(by: Int) = findViewById<EditText>(R.id.count).setText((count() + by).coerceIn(1, 50).toString())

    /** Clips straight from a link: only the sound and the chosen moments are fetched. */
    private fun clipsOnly(url: String, quality: String, cookies: String) {
        val chosen = options.read()?.toString()
        if (chosen == null) {
            Dialogs.tell(this, getString(R.string.options), getString(R.string.options_numbers))
            return
        }
        val shape = shape()
        val n = count()
        val app = applicationContext
        var mb = 0
        val files = mutableListOf<File>()
        val saved = mutableListOf<Pair<String, Uri>>()
        Jobs.run(app, getString(R.string.looking_up), { listener ->
            val out = File(app.cacheDir, "review")      // kept until the next video, to watch them again
            out.deleteRecursively()
            val got = JSONObject(fetcher(app).callAttr("clips_only", url, quality, out.absolutePath, chosen, shape, n,
                Jobs.Listener { d, o, w -> listener.progress(d, o, w) }, cookies).toString())
            mb = got.getInt("mb")
            val base = got.getString("title").replace(Regex("[^\\w .()\\[\\]-]"), "_").take(60)
            val made = got.getJSONArray("files")
            for (k in 0 until made.length()) {
                val file = File(made.getString(k))
                val name = "$base - ${file.name.removeSuffix(".mp4")}.mp4"
                files.add(file)
                saved.add(name to Saver.save(app, file, name))
            }
        }) { result ->
            result.onSuccess {
                clear()
                Work.video = null
                Work.title = ""
                Work.clips = files.map { Clip(0.0, 0.0, "", false, it) }
                Work.saved = saved
                Work.message = getString(R.string.only_done, saved.size, mb)
                Work.tab = 1
            }.onFailure { Work.message = Jobs.why(it) }
        }
    }

    /** No link needed: the video the owner downloaded in YouTube Studio. */
    private fun fromStudio(offer: SignIn.Offer) {
        val app = applicationContext
        val folder = downloads()
        Jobs.run(app, getString(R.string.studio_getting), { listener ->
            fetcher(app).callAttr("studio_download", offer.url, offer.cookie, offer.agent, offer.name, folder.absolutePath, listener).toString()
        }) { result ->
            result.onSuccess { load(File(it), "", File(it).nameWithoutExtension) }.onFailure { Work.message = Jobs.why(it) }
        }
    }

    private fun downloads() = File(getExternalFilesDir(null) ?: filesDir, "downloads").apply { mkdirs() }

    /** Videos fetched earlier, to open one again. */
    private fun fetched() {
        val videos = downloads().listFiles { f -> f.extension.lowercase() in setOf("mp4", "mkv", "webm") }
            ?.sortedByDescending { it.lastModified() }.orEmpty()
        if (videos.isEmpty()) {
            Dialogs.tell(this, getString(R.string.fetched_title), getString(R.string.fetched_none))
            return
        }
        Dialogs.one(this, getString(R.string.fetched_title), videos.map { it.nameWithoutExtension }, getString(R.string.cancel)) { i ->
            val video = videos[i]
            val subs = downloads().listFiles { f -> f.name.startsWith(video.nameWithoutExtension + ".") && f.extension == "srt" }
            load(video, subs?.minByOrNull { it.name }?.absolutePath ?: "", video.nameWithoutExtension)
            draw()
        }
    }

    private fun fetcher(app: android.content.Context): com.chaquo.python.PyObject {
        Engine.get(app)
        return com.chaquo.python.Python.getInstance().getModule("clips_fetch")
    }

    private fun offerUpdate() {
        val app = applicationContext
        Jobs.run(app, getString(R.string.checking), { _ -> fetcher(app).callAttr("version").toString() }) { result ->
            result.onSuccess {
                Work.message = ""
                Dialogs.ask(this, getString(R.string.update_title), getString(R.string.update_text, it), getString(R.string.update), getString(R.string.cancel)) { update() }
            }.onFailure { Work.message = Jobs.why(it) }
        }
    }

    private fun update() {
        val app = applicationContext
        Jobs.run(app, getString(R.string.updating), { _ -> fetcher(app).callAttr("update").toString() }) { result ->
            result.onSuccess {
                val got = JSONObject(it)
                Work.message = getString(if (got.getBoolean("changed")) R.string.updated else R.string.already_newest, got.getString("version"))
            }.onFailure { Work.message = Jobs.why(it) }
        }
    }

    /** Before a long job, say so if the battery is low and the phone is not charging. */
    private fun withBattery(go: () -> Unit) {
        val low = Phone.lowBattery(this)
        if (low == null) go()
        else Dialogs.ask(this, getString(R.string.battery_title), getString(R.string.battery_text, low), getString(R.string.go_on), getString(R.string.cancel), go)
    }

    private fun offerRecording(url: String, title: String, cookies: String) {
        if (Recorder.running) {
            Dialogs.tell(this, getString(R.string.live_title), getString(R.string.one_recording))
            return
        }
        val lines = listOfNotNull(Phone.lowBattery(this)?.let { getString(R.string.battery_text, it) }, title, getString(R.string.live_text))
        Dialogs.ask(this, getString(R.string.live_title), lines.joinToString("\n"), getString(R.string.record), getString(R.string.cancel)) {
            Recorder.start(this, url, downloads(), cookies)
            draw()
        }
    }

    /** A copy of what is recorded, to cut clips from while the recording goes on. */
    private fun useSoFar() {
        val app = applicationContext
        val work = Recorder.work ?: return
        Jobs.run(app, getString(R.string.opening), { _ -> fetcher(app).callAttr("so_far", work).toString() }) { result ->
            result.onSuccess { load(File(it), "", File(it).nameWithoutExtension) }.onFailure { Work.message = Jobs.why(it) }
        }
    }

    /** Say how long and how big before anything is downloaded. */
    private fun offer(url: String, quality: String, found: JSONObject, cookies: String) {
        if (found.optBoolean("live")) {
            offerRecording(url, found.getString("title"), cookies)
            return
        }
        val folder = downloads()
        val free = folder.usableSpace / 1_000_000
        val size = found.getLong("bytes") / 1_000_000
        if (size * 2 > free) {      // the video and its two parts exist side by side while it is put together
            Dialogs.tell(this, getString(R.string.fetch_title), getString(R.string.fetch_no_room, size, free))
            return
        }
        val lines = listOfNotNull(
            Phone.lowBattery(this)?.let { getString(R.string.battery_text, it) },
            found.getString("title"),
            found.getInt("seconds").takeIf { it > 0 }?.let { getString(R.string.fetch_length, clock(it.toDouble())) },
            if (size > 0) getString(R.string.fetch_size, size, free) else getString(R.string.fetch_size_unknown, free),
        )
        Dialogs.ask(this, getString(R.string.fetch_title), lines.joinToString("\n"), getString(R.string.fetch), getString(R.string.cancel)) {
            download(url, quality, folder, cookies)
        }
    }

    private fun download(url: String, quality: String, folder: File, cookies: String) {
        val app = applicationContext
        Jobs.run(app, getString(R.string.looking_up), { listener ->
            fetcher(app).callAttr("fetch", url, folder.absolutePath, quality, listener, cookies).toString()
        }) { result ->
            result.onSuccess {
                val got = JSONObject(it)
                load(File(got.getString("video")), got.getString("subs"), got.getString("title"))
            }.onFailure { Work.message = Jobs.why(it) }
        }
    }

    /** A picked or shared video is copied into the app first: ffmpeg needs a real file. */
    private fun useVideo(uri: Uri) {
        val app = applicationContext
        var name = uri.lastPathSegment?.substringAfterLast('/') ?: "video"
        var size = 0L
        runCatching {
            app.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use {
                if (it.moveToFirst()) {
                    if (!it.isNull(0)) name = it.getString(0)
                    if (!it.isNull(1)) size = it.getLong(1)
                }
            }
        }
        // the copy of the video opened before is deleted first, so its room counts as free
        val old = File(cacheDir, "picked").listFiles()?.sumOf { it.length() } ?: 0L
        val free = cacheDir.usableSpace + old
        if (size + Phone.SPARE > free) {
            Dialogs.tell(this, getString(R.string.space_title), getString(R.string.open_no_room, size / 1_000_000, free / 1_000_000))
            return
        }
        val safe = name.replace(Regex("[^\\w .()\\[\\]-]"), "_").takeLast(80)
        Jobs.run(app, getString(R.string.opening), { _ ->
            val dir = File(app.cacheDir, "picked")
            dir.deleteRecursively()
            dir.mkdirs()
            val to = File(dir, safe)
            app.contentResolver.openInputStream(uri)!!.use { from -> to.outputStream().use { from.copyTo(it) } }
            to
        }) { result ->
            result.onSuccess { load(it, "", it.nameWithoutExtension) }.onFailure { Work.message = Jobs.why(it) }
        }
    }

    private fun clear() {
        Work.clips = emptyList()
        Work.at = 0
        Work.approved.clear()
        Work.skipped.clear()
        Work.saved = emptyList()
        Work.trimOpen = false
        Work.thumbOf = ""
        Work.thumb = null
    }

    /** A new video: its clips are suggested as soon as the screen is free. */
    private fun load(video: File, subs: String, title: String) {
        clear()
        Work.video = video
        Work.subs = subs
        Work.hints = ""
        Work.chat = ""
        Work.title = title
        Work.message = getString(R.string.ready_to_suggest)
        Work.wantSuggest = true
    }

    private fun suggest() {
        withBattery { measure() }
    }

    private fun measure() {
        val video = Work.video ?: return
        val app = applicationContext
        val subs = Work.subs
        val hints = Work.hints
        val chat = Work.chat
        val chosen = options.read()
        if (chosen == null) {
            Dialogs.tell(this, getString(R.string.options), getString(R.string.options_numbers))
            return
        }
        Jobs.run(app, getString(R.string.measuring), { listener ->
            Engine.get(app).callAttr("suggest", video.absolutePath, subs, hints, chat, chosen.toString(), listener).toString()
        }) { result ->
            result.onSuccess {
                val got = JSONObject(it)
                val clips = got.getJSONArray("clips")
                clear()
                Work.clips = (0 until clips.length()).map { i ->
                    val c = clips.getJSONObject(i)
                    Clip(c.getDouble("start"), c.getDouble("end"), c.getString("why"), c.getBoolean("flashing"))
                }
                val notes = got.getJSONArray("notes")
                Work.message = (0 until notes.length()).joinToString("\n") { n -> notes.getString(n) }
                Work.tab = 1
            }.onFailure { Work.message = Jobs.why(it) }
        }
    }

    private fun shape() = shapes[findViewById<Spinner>(R.id.shape).selectedItemPosition]

    private fun move(to: Int) {
        Work.at = to.coerceIn(0, (Work.clips.size - 1).coerceAtLeast(0))
        Work.trimOpen = false
        draw()
    }

    /** Skipping or approving goes on to the next one not yet looked at; after the last, to Upload. */
    private fun onward() {
        val left = Work.clips.indices.filter { it !in Work.approved && it !in Work.skipped }
        val next = left.firstOrNull { it > Work.at } ?: left.firstOrNull()
        if (next != null) move(next)
        else {
            Work.tab = 2
            draw()
        }
    }

    private fun skip() {
        Work.approved.remove(Work.at)
        Work.skipped.add(Work.at)
        Work.message = ""
        onward()
    }

    /** As on the PC, two approved clips never overlap, and flashing is never approved without asking. */
    private fun approve() {
        val i = Work.at
        val c = Work.clips[i]
        val clash = if (c.file != null) null else
            Work.approved.firstOrNull { it != i && c.start < Work.clips[it].end && Work.clips[it].start < c.end }
        if (clash != null) {
            Work.message = getString(R.string.overlaps, clash + 1)
            draw()
            return
        }
        val yes = {
            Work.skipped.remove(i)
            Work.approved.add(i)
            Work.message = ""
            onward()
        }
        if (c.flashing) Dialogs.ask(this, getString(R.string.flashing_title), getString(R.string.approve_flashing),
            getString(R.string.approve), getString(R.string.cancel)) { yes() }
        else yes()
    }

    private fun trim(start: Int, end: Int) {
        val video = Work.video ?: return
        val i = Work.at
        val c = Work.clips[i]
        val from = (c.start + start).coerceAtLeast(0.0)
        val to = c.end + end
        if (to - from < 5.0) {
            Work.message = getString(R.string.too_short)
            draw()
            return
        }
        val app = applicationContext
        Jobs.run(app, getString(R.string.checking_trim), { _ -> Engine.get(app).callAttr("flashing", video.absolutePath, from, to).toBoolean() }) { result ->
            result.onSuccess {
                c.start = from
                c.end = to
                c.flashing = it
                Work.approved.remove(i)      // changed, so to be approved again
                Work.message = ""
            }.onFailure { Work.message = Jobs.why(it) }
        }
    }

    private fun watchClip() {
        val c = Work.clips[Work.at]
        val play = {
            val path = c.file ?: Work.video
            startActivity(Intent(this, WatchActivity::class.java).putExtra("path", path?.absolutePath)
                .putExtra("start", c.start).putExtra("end", if (c.file == null) c.end else 100000.0)
                .putExtra("shape", if (c.file == null) shape() else "blur"))
        }
        if (!c.flashing) play()
        else Dialogs.ask(this, getString(R.string.flashing_title), getString(R.string.flashing_text),
            getString(R.string.play), getString(R.string.dont_play)) { play() }
    }

    /** Save the approved clips: cut them from the loaded video. */
    private fun cut() {
        val video = Work.video ?: return
        if (Work.approved.isEmpty()) return
        val numbers = Work.approved.toList()
        val seconds = numbers.sumOf { Work.clips[it].end - Work.clips[it].start }
        val need = Phone.bytesToCut(seconds)
        val free = minOf(cacheDir.usableSpace, Environment.getExternalStorageDirectory().usableSpace)
        if (need > free) {
            Dialogs.tell(this, getString(R.string.space_title), getString(R.string.cut_no_room, need / 1_000_000, free / 1_000_000))
            return
        }
        withBattery { cutNow(video, numbers) }
    }

    private fun cutNow(video: File, numbers: List<Int>) {
        val picks = JSONArray()
        for (i in numbers) picks.put(JSONObject().put("start", Work.clips[i].start).put("end", Work.clips[i].end))
        val shape = shape()
        val app = applicationContext
        val base = video.nameWithoutExtension.replace(Regex("[^\\w .()\\[\\]-]"), "_").take(60)
        Jobs.run(app, getString(R.string.cutting), { listener ->
            val out = File(app.cacheDir, "cut")
            out.deleteRecursively()
            try {
                val made = JSONArray(Engine.get(app).callAttr("cut", video.absolutePath, picks.toString(), shape, out.absolutePath, listener).toString())
                (0 until made.length()).map { k ->
                    val name = "$base - clip ${numbers[k] + 1}.mp4"
                    name to Saver.save(app, File(made.getString(k)), name)
                }
            } finally {
                out.deleteRecursively()
            }
        }) { result ->
            result.onSuccess {
                Work.saved = it
                Work.message = getString(R.string.saved_to)
            }.onFailure { Work.message = Jobs.why(it) }
        }
    }

    private fun share(uri: Uri) {
        val send = Intent(Intent.ACTION_SEND).setType("video/mp4").putExtra(Intent.EXTRA_STREAM, uri)
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        startActivity(Intent.createChooser(send, getString(R.string.share)))
    }

    private fun draw() {
        val recorded = Recorder.pending
        if (recorded != null && !Jobs.state.running) {
            Recorder.pending = null
            recorded.onSuccess {
                val got = JSONObject(it)
                val video = File(got.getString("video"))
                load(video, "", video.nameWithoutExtension)
                Work.message = got.getString("problem").ifEmpty { getString(R.string.recorded) }
            }.onFailure { Work.message = Jobs.why(it) }
        }
        val next = Jobs.pending
        if (next != null) {
            Jobs.pending = null
            next()
        }
        val state = Jobs.state
        val busy = state.running
        if (!busy && Work.wantSuggest && options.read() != null) {
            Work.wantSuggest = false
            findViewById<View>(R.id.status).post { suggest() }
        }
        text(R.id.title, listOf(R.string.app_name, R.string.tab_review, R.string.tab_upload)[Work.tab].let { getString(it) })
        if (Work.tab == 1 && Work.clips.isNotEmpty()) text(R.id.title, getString(R.string.clip_of, Work.at + 1, Work.clips.size))
        text(R.id.status, if (busy) state.what else Work.message.ifEmpty { if (Work.tab == 0) getString(R.string.nothing_yet) else "" })
        show(R.id.status, findViewById<TextView>(R.id.status).text.isNotEmpty())
        val bar = findViewById<ProgressBar>(R.id.progress)
        bar.visibility = if (busy) View.VISIBLE else View.GONE
        bar.isIndeterminate = state.of <= 0.0
        if (state.of > 0.0) bar.progress = (1000 * state.done / state.of).toInt()
        bar.progressTintList = ColorStateList.valueOf(Color.parseColor("#e8833a"))
        show(R.id.cancel, busy)
        show(R.id.recording, Recorder.running)
        text(R.id.recordingStatus, getString(if (Recorder.stopping) R.string.saving_recording else R.string.recording_live, Recorder.bytes / 1_000_000))
        for ((i, id) in tabs.withIndex()) {
            show(panels[i], i == Work.tab)
            val b = findViewById<Button>(id)
            b.setTextColor(Color.parseColor(if (i == Work.tab) "#e8833a" else "#b9aea4"))
            b.isSelected = i == Work.tab
        }
        drawGet(busy)
        drawReview(busy)
        drawUpload(busy)
    }

    private fun show(tab: Int) {
        Work.tab = tab
        Work.message = ""
        findViewById<ScrollView>(R.id.scroll).scrollTo(0, 0)
        draw()
    }

    private fun drawGet(busy: Boolean) {
        show(R.id.start, Work.listed.isEmpty())
        show(R.id.listed, Work.listed.isNotEmpty())
        text(R.id.freeSpace, getString(R.string.free_space, filesDir.usableSpace / 1e9))
        text(R.id.videoName, Work.title)
        show(R.id.videoName, Work.title.isNotEmpty())
        show(R.id.suggest, Work.video != null && !busy)
        show(R.id.moreBox, Work.moreOpen)
        text(R.id.moreButton, getString(if (Work.moreOpen) R.string.less_options else R.string.more_options))
        text(R.id.inputs, listOf(R.string.subs_file to Work.subs, R.string.hints_file to Work.hints, R.string.chat_file to Work.chat)
            .filter { it.second.isNotEmpty() }.joinToString("\n") { "${getString(it.first)}: ${File(it.second).name.substringAfter('_')}" })
        for (id in listOf(R.id.fetch, R.id.pick, R.id.fetched, R.id.update, R.id.signIn, R.id.studio, R.id.onlyClips, R.id.count,
                R.id.fewer, R.id.more, R.id.getPicked)) findViewById<View>(id).isEnabled = !busy
        if (Recorder.running) findViewById<View>(R.id.update).isEnabled = false
        drawListed()
    }

    /** One video of a channel or playlist. A whole video that will not fit is greyed; clips alone always fit. */
    private fun drawListed() {
        val group = findViewById<RadioGroup>(R.id.videos)
        group.setOnCheckedChangeListener(null)
        group.removeAllViews()
        val quality = qualities[findViewById<Spinner>(R.id.quality).selectedItemPosition]
        val free = filesDir.usableSpace / 1e9
        var greyed = false
        Work.listed.forEachIndexed { i, v ->
            val gb = v.seconds / 3600.0 * (GB_PER_HOUR[quality] ?: 2)
            val length = if (v.seconds > 0) clock(v.seconds.toDouble()) else ""
            val row = RadioButton(this)
            row.id = i + 1
            row.minHeight = (56 * resources.displayMetrics.density).toInt()
            row.text = v.title + "\n" + if (v.seconds > 0) getString(R.string.about_size, length, gb) else length
            row.isEnabled = onlyClips() || gb * 2 <= free
            greyed = greyed || !row.isEnabled
            group.addView(row)
        }
        if (Work.picked >= 0) group.check(Work.picked + 1)
        group.setOnCheckedChangeListener { _, id -> if (id > 0) Work.picked = id - 1 }
        show(R.id.tooBig, greyed)
    }

    private fun drawReview(busy: Boolean) {
        show(R.id.reviewEmpty, Work.clips.isEmpty())
        show(R.id.reviewClip, Work.clips.isNotEmpty())
        val c = Work.clips.getOrNull(Work.at) ?: return
        val mark = when (Work.at) {
            in Work.approved -> getString(R.string.approved_mark) + ". "
            in Work.skipped -> getString(R.string.skipped_mark) + ". "
            else -> ""
        }
        text(R.id.approvedCount, mark + getString(R.string.approved_count, Work.approved.size))
        text(R.id.times, if (c.file != null) getString(R.string.clip_saved, Work.at + 1)
            else getString(R.string.clip_times, clock(c.start), clock(c.end), (c.end - c.start).toInt()))
        text(R.id.why, listOf(if (c.why.isEmpty()) "" else getString(R.string.why, c.why), if (c.flashing) getString(R.string.has_flashing) else "")
            .filter { it.isNotEmpty() }.joinToString("\n"))
        show(R.id.trim, c.file == null)
        show(R.id.trimBox, c.file == null && Work.trimOpen)
        for (id in listOf(R.id.skip, R.id.approve, R.id.startEarlier, R.id.startLater, R.id.endEarlier, R.id.endLater))
            findViewById<View>(id).isEnabled = !busy
        findViewById<View>(R.id.previous).isEnabled = Work.at > 0
        findViewById<View>(R.id.next).isEnabled = Work.at < Work.clips.size - 1
        thumbnail(c)
    }

    /** A still frame of the clip, read off the screen's thread. */
    private fun thumbnail(c: Clip) {
        val path = (c.file ?: Work.video ?: return).absolutePath
        val at = if (c.file != null) 1.0 else c.start + 1
        val key = "$path@$at"
        val view = findViewById<ImageView>(R.id.thumb)
        if (key != Work.thumbOf) {
            Work.thumbOf = key
            Work.thumb = null
            Thread {
                val frame = runCatching {
                    val r = MediaMetadataRetriever()
                    try {
                        r.setDataSource(path)
                        r.getScaledFrameAtTime((at * 1_000_000).toLong(), MediaMetadataRetriever.OPTION_CLOSEST_SYNC, 640, 640)
                    } finally {
                        r.release()
                    }
                }.getOrNull()
                runOnUiThread {
                    if (Work.thumbOf == key) {
                        Work.thumb = frame
                        view.setImageBitmap(frame)
                    }
                }
            }.start()
        }
        view.setImageBitmap(Work.thumb)
    }

    private fun drawUpload(busy: Boolean) {
        text(R.id.uploadCount, if (Work.approved.isEmpty()) getString(R.string.upload_none) else getString(R.string.approved_clips, Work.approved.size))
        val canCut = Work.video != null && Work.approved.isNotEmpty()
        show(R.id.cut, canCut && !busy)
        text(R.id.cut, getString(R.string.save_clips, Work.approved.size))
        uploads.draw(approvedItems(), busy)
        drawSaved()
    }

    /** The approved clips for the uploader. One from the loaded video is cut just before it goes, one at a time. */
    private fun approvedItems(): List<UploadTab.Item> {
        val video = Work.video
        val shape = shape()
        val app = applicationContext
        return Work.approved.toList().mapNotNull { i ->
            val c = Work.clips[i]
            if (c.file != null) {
                val name = Work.saved.getOrNull(i)?.first?.removeSuffix(".mp4") ?: return@mapNotNull null
                UploadTab.Item(name, name) { c.file }
            } else {
                if (video == null) return@mapNotNull null
                val title = "${video.nameWithoutExtension.take(80)} - clip ${i + 1}"
                val pick = JSONArray().put(JSONObject().put("start", c.start).put("end", c.end)).toString()
                UploadTab.Item("${video.name}|${c.start}-${c.end}|$shape", title) {
                    val out = File(app.cacheDir, "upload")
                    out.deleteRecursively()
                    val made = Engine.get(app).callAttr("cut", video.absolutePath, pick, shape, out.absolutePath, Jobs.Listener { _, _, _ -> })
                    File(JSONArray(made.toString()).getString(0))
                }
            }
        }
    }

    private fun drawSaved() {
        val list = findViewById<LinearLayout>(R.id.saved)
        list.removeAllViews()
        for ((i, one) in Work.saved.withIndex()) {
            val (name, uri) = one
            if (Work.video == null && i !in Work.approved) continue      // of a link's clips, only the approved ones
            val row = layoutInflater.inflate(R.layout.row_saved, list, false)
            row.findViewById<TextView>(R.id.name).text = name
            row.findViewById<Button>(R.id.share).setOnClickListener { share(uri) }
            list.addView(row)
        }
    }

    private fun clock(seconds: Double): String {
        val s = seconds.toInt()
        return if (s >= 3600) "%d:%02d:%02d".format(s / 3600, s / 60 % 60, s % 60) else "%d:%02d".format(s / 60, s % 60)
    }

    private fun spinner(id: Int, items: List<String>) {
        val a = ArrayAdapter(this, android.R.layout.simple_spinner_item, items)
        a.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
        findViewById<Spinner>(id).adapter = a
    }

    private fun button(id: Int, action: () -> Unit) = findViewById<Button>(id).setOnClickListener { action() }
    private fun text(id: Int, value: String) { findViewById<TextView>(id).text = value }
    private fun show(id: Int, on: Boolean) { findViewById<View>(id).visibility = if (on) View.VISIBLE else View.GONE }
}
