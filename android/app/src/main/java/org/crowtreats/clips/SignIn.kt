package org.crowtreats.clips

/** The sign-in made in the app's own page, held in memory only until the one fetch it is for takes it. */
object SignIn {
    private var held: String? = null

    /** A video YouTube Studio offered for download, with what is needed to take it. */
    class Offer(val url: String, val cookie: String, val agent: String, val name: String)

    private var offered: Offer? = null

    fun offer(o: Offer) {
        offered = o
    }

    /** Hands the offer over once, then forgets it. */
    fun takeOffer(): Offer? = offered.also { offered = null }

    fun put(cookies: String) {
        held = cookies
    }

    /** Hands the sign-in over once, then forgets it. */
    fun take(): String? = held.also { held = null }

    fun ready() = held != null

    /**
     * The page's cookies ("a=1; b=2") as cookies.txt text for yt-dlp, or null while this is not yet a YouTube sign-in:
     * it needs LOGIN_INFO and one of the SAPISID cookies.
     */
    fun jar(header: String?): String? {
        val pairs = header.orEmpty().split(";").mapNotNull {
            val at = it.indexOf('=')
            if (at < 1) null else it.substring(0, at).trim() to it.substring(at + 1).trim()
        }.filter { (name, value) -> (name + value).none { c -> c == '\t' || c == '\r' || c == '\n' } }
        val names = pairs.map { it.first }.toSet()
        if ("LOGIN_INFO" !in names || ("SAPISID" !in names && "__Secure-3PAPISID" !in names)) return null
        return "# Netscape HTTP Cookie File\n" + pairs.joinToString("") { (name, value) ->
            ".youtube.com\tTRUE\t/\tTRUE\t2147483647\t$name\t$value\n"
        }
    }
}
