package org.crowtreats.clips

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/** Nothing but clips_fetch.py, the uploader, and the sign-in page the user opens, may reach the internet. */
class NetworkOnlyInFetchTest {
    private val network = Regex("""\b(yt_dlp|urllib|socket|http\.client|requests)\b|java\.net|HttpURLConnection|OkHttp|WebView|DownloadManager""")

    private fun sources() = listOf("src/main/java", "src/main/python", "../..").flatMap { root ->
        val dir = File(root)
        if (root == "../..") dir.listFiles()!!.filter { it.name == "clips_core.py" || it.name == "clips_ffmpeg.py" || it.name == "clips_upload.py" }
        else dir.walk().filter { it.isFile && (it.extension == "kt" || it.extension == "py") }.toList()
    }

    @Test fun onlyTheFetchModuleUsesTheNetwork() {
        val files = sources()
        assertTrue("sources were found", files.size >= 8)
        val users = files.filter { f -> f.readLines().any { !it.trim().startsWith("#") && !it.trim().startsWith("*") && network.containsMatchIn(it) } }
        // ytdlp_version() only reads the version number
        val allowed = users.filter { it.name == "clips_android.py" && it.readText().split("yt_dlp").size == 3 }
        assertEquals(listOf("SignInActivity.kt", "clips_fetch.py", "clips_upload.py"), (users - allowed.toSet()).map { it.name }.sorted())
    }
}
