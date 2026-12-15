package org.crowtreats.clips

/**
 * Pulls a YouTube video link out of the text the YouTube app shares ("Title https://youtu.be/ID?si=...").
 * Same rules as clips_youtube.parse on the PC: only youtube.com, www.youtube.com, m.youtube.com and youtu.be;
 * a video link (watch?v=, youtu.be/, shorts/, live/) becomes the plain link of that one video, even with &list= on it;
 * playlist and channel links are reported as lists; anything else is refused.
 */
object SharedLink {
    enum class Kind { VIDEO, LIST }

    data class Found(val kind: Kind, val url: String)

    private val urlRegex = Regex("""https?://[^\s<>"']+""", RegexOption.IGNORE_CASE)
    private val idRegex = Regex("""^[A-Za-z0-9_-]{11}$""")
    private val hosts = setOf("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be")

    fun find(text: String?): Found? {
        if (text == null) return null
        for (m in urlRegex.findAll(text)) {
            val f = parse(m.value.trimEnd('.', ',', ')', ';', '!', '?'))
            if (f != null) return f
        }
        return null
    }

    fun parse(link: String): Found? {
        val rest = link.substringAfter("://", "")
        if (rest.isEmpty()) return null
        val hostAndPath = rest.substringBefore('#')
        val host = hostAndPath.substringBefore('/').substringBefore('?').substringBefore(':').lowercase()
        if (host !in hosts) return null
        val cut = hostAndPath.indexOfFirst { it == '/' || it == '?' }
        val afterHost = if (cut < 0) "" else hostAndPath.substring(cut)
        val path = afterHost.substringBefore('?').trimEnd('/')
        val query = queryOf(afterHost)
        if (host == "youtu.be") {
            val id = path.trimStart('/').substringBefore('/')
            return video(id)
        }
        when {
            path == "/watch" -> {
                val v = query["v"]
                if (v != null) return video(v)
                val list = query["list"]
                return if (list != null) Found(Kind.LIST, "https://www.youtube.com/playlist?list=$list") else null
            }
            path.startsWith("/shorts/") || path.startsWith("/live/") -> return video(path.split('/').getOrElse(2) { "" })
            path == "/playlist" -> {
                val list = query["list"] ?: return null
                return Found(Kind.LIST, "https://www.youtube.com/playlist?list=$list")
            }
            path.startsWith("/@") || path.startsWith("/channel/") || path.startsWith("/c/") || path.startsWith("/user/") ->
                return Found(Kind.LIST, "https://www.youtube.com" + channelPath(path))
        }
        return null
    }

    /** As on the PC: of a channel's pages only videos, streams and shorts are kept ("live" is streams); a link to any
     *  other page (featured, about, home) means the channel itself, so the phone asks which part. */
    private fun channelPath(path: String): String {
        val parts = path.trim('/').split('/')
        val base = parts.take(if (parts[0].startsWith("@")) 1 else 2)
        val part = when (val next = parts.getOrNull(base.size)) {
            "videos", "streams", "shorts" -> next
            "live" -> "streams"
            else -> null
        }
        return "/" + (base + listOfNotNull(part)).joinToString("/")
    }

    private fun video(id: String): Found? =
        if (idRegex.matches(id)) Found(Kind.VIDEO, "https://www.youtube.com/watch?v=$id") else null

    private fun queryOf(afterHost: String): Map<String, String> {
        val q = afterHost.substringAfter('?', "")
        if (q.isEmpty()) return emptyMap()
        return q.split('&').mapNotNull {
            val k = it.substringBefore('=')
            if (k.isEmpty() || !it.contains('=')) null else k to it.substringAfter('=')
        }.toMap()
    }
}
