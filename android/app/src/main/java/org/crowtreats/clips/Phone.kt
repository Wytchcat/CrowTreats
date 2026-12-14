package org.crowtreats.clips

import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.BatteryManager

/** What the phone has left, to warn before a long job. */
object Phone {
    const val LOW = 20                  // percent
    const val SPARE = 100_000_000L      // bytes left alone for the phone itself

    /** The battery's percentage if it is low and the phone is not charging, else null. */
    fun lowBattery(context: Context): Int? {
        val b = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED)) ?: return null
        return low(b.getIntExtra(BatteryManager.EXTRA_LEVEL, -1), b.getIntExtra(BatteryManager.EXTRA_SCALE, -1),
            b.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) != 0)
    }

    fun low(level: Int, scale: Int, plugged: Boolean): Int? {
        if (plugged || level < 0 || scale <= 0) return null
        val percent = level * 100 / scale
        return if (percent < LOW) percent else null
    }

    /** Room to cut this many seconds: 8 Mbit/s of picture and a little sound, twice over (the clip is made in the
     * app's cache and then copied to the gallery), and what is left alone. */
    fun bytesToCut(seconds: Double): Long = (seconds * 1_020_000 * 2).toLong() + SPARE
}
