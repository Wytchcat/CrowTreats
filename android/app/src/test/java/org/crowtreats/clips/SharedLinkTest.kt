package org.crowtreats.clips

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class SharedLinkTest {
    private val id = "dQw4w9WgXcQ"
    private val canon = "https://www.youtube.com/watch?v=$id"

    @Test fun titleAndShortLink() {
        val f = SharedLink.find("Some video title https://youtu.be/$id?si=abc123")
        assertEquals(SharedLink.Found(SharedLink.Kind.VIDEO, canon), f)
    }

    @Test fun linkAlone() = assertEquals(SharedLink.Found(SharedLink.Kind.VIDEO, canon), SharedLink.find("https://www.youtube.com/watch?v=$id"))

    @Test fun mobileHostAndExtraParams() =
        assertEquals(SharedLink.Found(SharedLink.Kind.VIDEO, canon), SharedLink.find("https://m.youtube.com/watch?feature=share&v=$id&t=30"))

    @Test fun videoLinkWithListIsThatOneVideo() =
        assertEquals(SharedLink.Found(SharedLink.Kind.VIDEO, canon), SharedLink.find("https://www.youtube.com/watch?v=$id&list=PLabc"))

    @Test fun shortsAndLive() {
        assertEquals(SharedLink.Found(SharedLink.Kind.VIDEO, canon), SharedLink.find("https://www.youtube.com/shorts/$id"))
        assertEquals(SharedLink.Found(SharedLink.Kind.VIDEO, canon), SharedLink.find("https://www.youtube.com/live/$id?feature=share"))
    }

    @Test fun playlistAndChannelAreLists() {
        assertEquals(SharedLink.Found(SharedLink.Kind.LIST, "https://www.youtube.com/playlist?list=PLabc123"), SharedLink.find("https://www.youtube.com/playlist?list=PLabc123"))
        assertEquals(SharedLink.Found(SharedLink.Kind.LIST, "https://www.youtube.com/@somechannel"), SharedLink.find("look https://www.youtube.com/@somechannel"))
    }

    @Test fun channelPagesAreKeptOrDropped() {
        val c = "https://www.youtube.com/@somechannel"
        fun list(u: String) = SharedLink.Found(SharedLink.Kind.LIST, u)
        assertEquals(list("$c/streams"), SharedLink.find("$c/streams"))
        assertEquals(list("$c/videos"), SharedLink.find("$c/videos?view=0"))
        assertEquals(list("$c/shorts"), SharedLink.find("$c/shorts"))
        assertEquals(list("$c/streams"), SharedLink.find("$c/live"))
        assertEquals(list(c), SharedLink.find("$c/featured"))      // the main-page mix: asked which part instead
        assertEquals(list(c), SharedLink.find("$c/about"))
        assertEquals(list("https://www.youtube.com/channel/UCabc/streams"), SharedLink.find("https://www.youtube.com/channel/UCabc/streams"))
        assertEquals(list("https://www.youtube.com/channel/UCabc"), SharedLink.find("https://www.youtube.com/channel/UCabc/featured"))
    }

    @Test fun trailingPunctuationIsDropped() =
        assertEquals(SharedLink.Found(SharedLink.Kind.VIDEO, canon), SharedLink.find("See (https://youtu.be/$id)."))

    // should-not-match cases
    @Test fun otherSitesAreRefused() {
        assertNull(SharedLink.find("https://example.com/watch?v=$id"))
        assertNull(SharedLink.find("https://youtube.com.evil.example/watch?v=$id"))
        assertNull(SharedLink.find("https://notyoutube.com/watch?v=$id"))
    }

    @Test fun noLinkNoMatch() {
        assertNull(SharedLink.find(null))
        assertNull(SharedLink.find("just some words"))
        assertNull(SharedLink.find("https://www.youtube.com/"))
    }

    @Test fun badIdIsRefused() {
        assertNull(SharedLink.find("https://youtu.be/short"))
        assertNull(SharedLink.find("https://www.youtube.com/watch?v=abc"))
    }

    @Test fun firstGoodLinkWins() =
        assertEquals(canon, SharedLink.find("https://example.com/x https://youtu.be/$id")!!.url)
}
