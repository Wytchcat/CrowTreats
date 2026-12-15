package org.crowtreats.clips

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.ColorStateList
import android.graphics.Color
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

/** The one screen: get a video (shared link, pasted link or gallery), suggest, watch, tick, cut, share. */
class MainActivity : AppCompatActivity() {
    private class Suggestion(val start: Double, val end: Double, val why: String, val overlaps: List<Int>, val flashing: Boolean)

    /** What is loaded now. Kept outside the screen so turning the phone or leaving the app loses nothing. */
    private object Work {
        var video: File? = null
        var subs = ""
        var hints = ""
        var chat = ""
        var title = ""
        var suggestions = listOf<Suggestion>()
        val ticked = sortedSetOf<Int>()
        var saved = listOf<Pair<String, Uri>>()
        var message = ""
        var optionsOpen = false
    }

    private enum class FileKind { SUBS, HINTS, CHAT, WEIGHTS }
    private var fileWanted = FileKind.SUBS
    private val GB_PER_HOUR = mapOf("1080p" to 2, "720p" to 1, "best" to 6)     // rough, for the warning before a batch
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
        button(R.id.optionsButton) { Work.optionsOpen = !Work.optionsOpen; draw() }
        button(R.id.subsFile) { choose(FileKind.SUBS) }
        button(R.id.hintsFile) { choose(FileKind.HINTS) }
        button(R.id.chatFile) { choose(FileKind.CHAT) }
        button(R.id.weightsFile) { choose(FileKind.WEIGHTS) }
        options = Options(this)
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) askNotify.launch(Manifest.permission.POST_NOTIFICATIONS)
        if (savedInstanceState == null) take(intent)
        draw()
    }

    private lateinit var options: Options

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
        val quality = qualities[findViewById<Spinner>(R.id.quality).selectedItemPosition]
        val app = applicationContext
        if (onlyClips()) {
            withBattery { clipsOnly(listOf(found.url), quality, cookies, onlyCount()) }
            return
        }
        Jobs.run(app, getString(R.string.looking_up), { _ -> fetcher(app).callAttr("look", found.url, quality, cookies).toString() }) { result ->
            result.onSuccess { offer(found.url, quality, JSONObject(it), cookies) }.onFailure { Work.message = Jobs.why(it) }
        }
    }

    private class Listed(val url: String, val title: String, val seconds: Int)

    /** A channel link that does not say which of its pages. */
    private val channel = Regex("""https://www\.youtube\.com/(@[^/]+|(channel|c|user)/[^/]+)""")

    private fun listVideos(url: String, cookies: String) {
        val app = applicationContext
        Jobs.run(app, getString(R.string.looking_up), { _ -> fetcher(app).callAttr("listing", url, cookies).toString() }) { result ->
            result.onSuccess {
                val a = JSONArray(it)
                val videos = (0 until a.length()).map { i -> a.getJSONObject(i).let { v -> Listed(v.getString("url"), v.getString("title"), v.getInt("seconds")) } }
                askRange(videos, it, "/playlist?" !in url, cookies)
            }.onFailure { Work.message = Jobs.why(it) }
        }
    }

    /** Which videos: by number, by date, or ticked by hand; and whether to cut each one afterwards. */
    private fun askRange(videos: List<Listed>, json: String, newestFirst: Boolean, cookies: String) {
        val view = layoutInflater.inflate(R.layout.range, null)
        if (onlyClips()) view.findViewById<EditText>(R.id.autoCount).setText(onlyCount().toString())
        fun text(id: Int) = view.findViewById<EditText>(id).text.toString().trim()
        fun cuts() = text(R.id.autoCount).toIntOrNull()?.coerceIn(0, 50) ?: 0
        Dialogs.form(this, getString(R.string.range_title, videos.size), view, getString(R.string.range_tick), getString(R.string.range_myself), {
            val asked = listOf(R.id.first, R.id.last, R.id.dayFrom, R.id.dayTo).map { text(it) }
            val n = cuts()
            val app = applicationContext
            Jobs.run(app, getString(R.string.looking_up), { listener ->
                fetcher(app).callAttr("choose", json, asked[0], asked[1], asked[2], asked[3], newestFirst, listener, cookies).toString()
            }) { result ->
                result.onSuccess {
                    val a = JSONArray(it)
                    choose(videos, cookies, (0 until a.length()).map { i -> a.getInt(i) }, n)
                }.onFailure { Work.message = Jobs.why(it) }
            }
        }, { choose(videos, cookies, emptyList(), cuts()) })
    }

    /** Tick the videos of a playlist or channel, then say how big the lot roughly is before anything is downloaded. */
    private fun choose(videos: List<Listed>, cookies: String, already: List<Int>, cuts: Int) {
        val quality = qualities[findViewById<Spinner>(R.id.quality).selectedItemPosition]
        val names = videos.map { if (it.seconds > 0) "${it.title}  (${clock(it.seconds.toDouble())})" else it.title }
        Dialogs.pick(this, getString(R.string.pick_videos, videos.size), names, getString(R.string.fetch), getString(R.string.cancel), already) { ticked ->
            if (ticked.isEmpty()) {
                Work.message = getString(R.string.tick_videos)
                draw()
                return@pick
            }
            val picks = ticked.map { videos[it] }
            if (cookies.isNotEmpty() && picks.size > 1) {
                Dialogs.tell(this, getString(R.string.fetch_title), getString(R.string.sign_in_one))
                return@pick
            }
            if (onlyClips()) {
                val n = if (cuts > 0) cuts else onlyCount()
                val lines = listOfNotNull(Phone.lowBattery(this)?.let { getString(R.string.battery_text, it) },
                    getString(R.string.only_batch, picks.size))
                Dialogs.ask(this, getString(R.string.fetch_title), lines.joinToString("\n"), getString(R.string.fetch), getString(R.string.cancel)) {
                    clipsOnly(picks.map { it.url }, quality, cookies, n)
                }
                return@pick
            }
            val gb = picks.sumOf { it.seconds } / 3600.0 * (GB_PER_HOUR[quality] ?: 2)
            val folder = downloads()
            val free = folder.usableSpace / 1_000_000_000.0
            if (gb * 2 > free) {
                Dialogs.tell(this, getString(R.string.space_title), getString(R.string.batch_no_room, gb, free))
                return@pick
            }
            val lines = listOfNotNull(Phone.lowBattery(this)?.let { getString(R.string.battery_text, it) },
                getString(R.string.batch_size, picks.size, gb, free))
            Dialogs.ask(this, getString(R.string.fetch_title), lines.joinToString("\n"), getString(R.string.fetch), getString(R.string.cancel)) {
                downloadAll(picks.map { it.url }, quality, folder, cookies, cuts)
            }
        }
    }

    /** One after another; the last one is opened. What was already fetched stays if a later one fails. */
    private fun downloadAll(urls: List<String>, quality: String, folder: File, cookies: String, cuts: Int) {
        val app = applicationContext
        val chosen = if (cuts > 0) options.read() else null
        if (cuts > 0 && chosen == null) {
            Dialogs.tell(this, getString(R.string.options), getString(R.string.options_numbers))
            return
        }
        val shape = shapes[findViewById<Spinner>(R.id.shape).selectedItemPosition]
        var got = 0
        var made = 0
        val failed = mutableListOf<Int>()
        Jobs.run(app, getString(R.string.looking_up), { listener ->
            var last = ""
            urls.forEachIndexed { n, url ->
                val head = app.getString(R.string.video_of, n + 1, urls.size)
                val tell = Jobs.Listener { d, o, w -> listener.progress(d, o, "$head $w") }
                try {      // one bad video does not stop the rest
                    if (JSONObject(fetcher(app).callAttr("look", url, quality, cookies).toString()).optBoolean("live")) return@forEachIndexed
                    last = fetcher(app).callAttr("fetch", url, folder.absolutePath, quality, tell, cookies).toString()
                    got++
                    if (chosen != null) made += cutBest(app, JSONObject(last), chosen.toString(), shape, cuts, tell)
                } catch (e: Exception) {
                    if (urls.size == 1 || Jobs.why(e) == "Cancelled.") throw e
                    failed.add(n + 1)
                }
            }
            last
        }) { result ->
            result.onSuccess {
                if (it.isEmpty()) {
                    Work.message = if (failed.isEmpty()) getString(R.string.only_live) else getString(R.string.batch_failed, failed.joinToString(", "))
                    return@onSuccess
                }
                val got = JSONObject(it)
                load(File(got.getString("video")), got.getString("subs"), got.getString("title"))
                Work.message = if (chosen != null) getString(R.string.batch_done, got, urls.size, made) else getString(R.string.fetched_all, got)
                if (failed.isNotEmpty()) Work.message += " " + getString(R.string.batch_failed, failed.joinToString(", "))
            }.onFailure { Work.message = Jobs.why(it) }
        }
    }

    private fun onlyClips() = findViewById<CheckBox>(R.id.onlyClips).isChecked

    private fun onlyCount() = findViewById<EditText>(R.id.onlyCount).text.toString().toIntOrNull()?.coerceIn(1, 50) ?: 5

    /** Clips of each video straight from its link: only the sound and the chosen moments are fetched. */
    private fun clipsOnly(urls: List<String>, quality: String, cookies: String, n: Int) {
        val chosen = options.read()?.toString()
        if (chosen == null) {
            Dialogs.tell(this, getString(R.string.options), getString(R.string.options_numbers))
            return
        }
        val shape = shapes[findViewById<Spinner>(R.id.shape).selectedItemPosition]
        val app = applicationContext
        var mb = 0
        val saved = mutableListOf<Pair<String, Uri>>()
        val failed = mutableListOf<Int>()
        Jobs.run(app, getString(R.string.looking_up), { listener ->
            urls.forEachIndexed { i, url ->
                val head = if (urls.size > 1) app.getString(R.string.video_of, i + 1, urls.size) + " " else ""
                val out = File(app.cacheDir, "cut")
                out.deleteRecursively()
                try {      // one bad video does not stop the rest
                    val got = JSONObject(fetcher(app).callAttr("clips_only", url, quality, out.absolutePath, chosen, shape, n,
                        Jobs.Listener { d, o, w -> listener.progress(d, o, head + w) }, cookies).toString())
                    mb += got.getInt("mb")
                    val base = got.getString("title").replace(Regex("[^\\w .()\\[\\]-]"), "_").take(60)
                    val files = got.getJSONArray("files")
                    for (k in 0 until files.length()) {
                        val file = File(files.getString(k))
                        val name = "$base - ${file.name.removeSuffix(".mp4")}.mp4"
                        saved.add(name to Saver.save(app, file, name))
                    }
                } catch (e: Exception) {
                    if (urls.size == 1 || Jobs.why(e) == "Cancelled.") throw e
                    failed.add(i + 1)
                } finally {
                    out.deleteRecursively()
                }
            }
        }) { result ->
            result.onSuccess {
                Work.saved = saved
                Work.message = getString(R.string.only_done, saved.size, mb)
                if (failed.isNotEmpty()) Work.message += " " + getString(R.string.batch_failed, failed.joinToString(", "))
            }.onFailure { Work.message = Jobs.why(it) }
        }
    }

    /** The best clips of one fetched video, saved to Movies/Clips. Returns how many. */
    private fun cutBest(app: android.content.Context, got: JSONObject, chosen: String, shape: String, n: Int, listener: Jobs.Listener): Int {
        val video = File(got.getString("video"))
        val base = video.nameWithoutExtension.replace(Regex("[^\\w .()\\[\\]-]"), "_").take(60)
        val out = File(app.cacheDir, "cut")
        out.deleteRecursively()
        try {
            val made = JSONArray(Engine.get(app).callAttr("auto", video.absolutePath, got.getString("subs"), chosen, shape, out.absolutePath, n, listener).toString())
            for (k in 0 until made.length()) Saver.save(app, File(made.getString(k)), "$base - clip ${k + 1}.mp4")
            return made.length()
        } finally {
            out.deleteRecursively()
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

    private fun load(video: File, subs: String, title: String) {
        Work.video = video
        Work.subs = subs
        Work.hints = ""
        Work.chat = ""
        Work.title = title
        Work.suggestions = emptyList()
        Work.ticked.clear()
        Work.saved = emptyList()
        Work.message = getString(R.string.ready_to_suggest)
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
                Work.suggestions = (0 until clips.length()).map { i ->
                    val c = clips.getJSONObject(i)
                    val o = c.getJSONArray("overlaps")
                    Suggestion(c.getDouble("start"), c.getDouble("end"), c.getString("why"),
                        (0 until o.length()).map { n -> o.getInt(n) - 1 }, c.getBoolean("flashing"))
                }
                Work.ticked.clear()
                val start = got.getJSONArray("ticked")     // the best five that don't overlap; flashing ones are left for the user
                for (n in 0 until start.length()) Work.ticked.add(start.getInt(n) - 1)
                val notes = got.getJSONArray("notes")
                Work.message = (0 until notes.length()).joinToString("\n") { n -> notes.getString(n) }
            }.onFailure { Work.message = Jobs.why(it) }
        }
    }

    private fun cut() {
        val video = Work.video ?: return
        if (Work.ticked.isEmpty()) {
            Work.message = getString(R.string.tick_first)
            draw()
            return
        }
        val numbers = Work.ticked.toList()
        val seconds = numbers.sumOf { Work.suggestions[it].end - Work.suggestions[it].start }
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
        for (i in numbers) picks.put(JSONObject().put("start", Work.suggestions[i].start).put("end", Work.suggestions[i].end))
        val shape = shapes[findViewById<Spinner>(R.id.shape).selectedItemPosition]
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
        text(R.id.status, if (busy) state.what else Work.message.ifEmpty { getString(R.string.nothing_yet) })
        val bar = findViewById<ProgressBar>(R.id.progress)
        bar.visibility = if (busy) View.VISIBLE else View.GONE
        bar.isIndeterminate = state.of <= 0.0
        if (state.of > 0.0) bar.progress = (1000 * state.done / state.of).toInt()
        bar.progressTintList = ColorStateList.valueOf(Color.parseColor("#e8833a"))
        show(R.id.cancel, busy)
        show(R.id.recording, Recorder.running)
        text(R.id.recordingStatus, getString(if (Recorder.stopping) R.string.saving_recording else R.string.recording_live, Recorder.bytes / 1_000_000))
        for (id in listOf(R.id.fetch, R.id.pick, R.id.fetched, R.id.update, R.id.signIn, R.id.studio, R.id.onlyClips, R.id.onlyCount)) findViewById<View>(id).isEnabled = !busy
        if (Recorder.running) findViewById<View>(R.id.update).isEnabled = false
        text(R.id.videoName, Work.title)
        show(R.id.videoName, Work.title.isNotEmpty())
        show(R.id.suggest, Work.video != null && !busy)
        val options = (Work.video != null || onlyClips()) && !busy
        show(R.id.optionsButton, options)
        show(R.id.options, options && Work.optionsOpen)
        text(R.id.inputs, listOf(R.string.subs_file to Work.subs, R.string.hints_file to Work.hints, R.string.chat_file to Work.chat)
            .filter { it.second.isNotEmpty() }.joinToString("\n") { "${getString(it.first)}: ${File(it.second).name.substringAfter('_')}" })
        show(R.id.cutRow, Work.suggestions.isNotEmpty() && !busy)
        drawSuggestions(busy)
        drawSaved()
    }

    private fun drawSuggestions(busy: Boolean) {
        val list = findViewById<LinearLayout>(R.id.list)
        list.removeAllViews()
        Work.suggestions.forEachIndexed { i, s ->
            val row = layoutInflater.inflate(R.layout.row_clip, list, false)
            val box = row.findViewById<CheckBox>(R.id.tick)
            box.text = getString(R.string.clip_line, i + 1, clock(s.start), clock(s.end), (s.end - s.start).toInt())
            box.isChecked = i in Work.ticked
            box.isEnabled = !busy
            box.setOnCheckedChangeListener { _, on -> tick(box, i, on) }
            row.findViewById<TextView>(R.id.why).text = s.why
            row.findViewById<Button>(R.id.watch).setOnClickListener {
                if (!s.flashing) watch(s)
                else Dialogs.ask(this, getString(R.string.flashing_title), getString(R.string.flashing_text),
                    getString(R.string.play), getString(R.string.dont_play)) { watch(s) }
            }
            list.addView(row)
        }
    }

    private fun watch(s: Suggestion) {
        startActivity(Intent(this, WatchActivity::class.java).putExtra("path", Work.video?.absolutePath)
            .putExtra("start", s.start).putExtra("end", s.end)
            .putExtra("shape", shapes[findViewById<Spinner>(R.id.shape).selectedItemPosition]))
    }

    /** As on the PC, two ticked clips never overlap. */
    private fun tick(box: CheckBox, i: Int, on: Boolean) {
        if (!on) {
            Work.ticked.remove(i)
            return
        }
        val clash = Work.suggestions[i].overlaps.filter { it in Work.ticked }
        if (clash.isEmpty()) Work.ticked.add(i)
        else {
            box.isChecked = false
            Work.message = getString(R.string.overlaps, i + 1, clash.joinToString(", ") { "${it + 1}" })
            text(R.id.status, Work.message)
        }
    }

    private fun drawSaved() {
        val list = findViewById<LinearLayout>(R.id.saved)
        list.removeAllViews()
        for ((name, uri) in Work.saved) {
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
