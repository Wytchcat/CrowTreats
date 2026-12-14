package org.crowtreats.clips

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PhoneTest {
    @Test fun warnsOnlyWhenLowAndNotCharging() {
        assertEquals(19, Phone.low(19, 100, false))
        assertEquals(5, Phone.low(10, 200, false))
        assertNull(Phone.low(20, 100, false))
        assertNull(Phone.low(5, 100, true))
        assertNull(Phone.low(-1, 100, false))       // the phone did not say
        assertNull(Phone.low(5, 0, false))
    }

    @Test fun aMinuteOfClipsNeedsAboutAQuarterGigabyte() {
        assertEquals(222_400_000L, Phone.bytesToCut(60.0))
    }
}
