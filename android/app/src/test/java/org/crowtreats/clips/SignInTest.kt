package org.crowtreats.clips

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

class SignInTest {
    @Test fun onlyAFullSignInCounts() {
        assertNotNull(SignIn.jar("LOGIN_INFO=a; SAPISID=b/c=d"))
        assertNotNull(SignIn.jar("LOGIN_INFO=a; __Secure-3PAPISID=b"))
        for (no in listOf(null, "", "LOGIN_INFO=a", "SAPISID=b", "XLOGIN_INFO=a; SAPISID=b", "LOGIN_INFO=a; APISID=b", "junk"))
            assertNull(no, SignIn.jar(no))
    }

    @Test fun linesAreCookiesTxt() {
        val rows = SignIn.jar("LOGIN_INFO=a; SAPISID=b/c=d")!!.trimEnd().split("\n")
        assertEquals("# Netscape HTTP Cookie File", rows[0])
        assertEquals(listOf(".youtube.com", "TRUE", "/", "TRUE", "2147483647", "SAPISID", "b/c=d"), rows[2].split("\t"))
    }

    @Test fun theSignInIsHandedOverOnce() {
        SignIn.put("x")
        assertEquals("x", SignIn.take())
        assertNull(SignIn.take())
    }
}
