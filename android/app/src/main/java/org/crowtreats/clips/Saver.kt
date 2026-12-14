package org.crowtreats.clips

import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import androidx.core.content.FileProvider
import java.io.File

/** Puts a finished clip where the gallery sees it (Movies/Clips) and returns an address that can be shared. */
object Saver {
    fun save(context: Context, file: File, name: String): Uri {
        if (Build.VERSION.SDK_INT < 29) {       // Android 8 and 9: the app's own Movies folder, no storage permission
            val dir = File(context.getExternalFilesDir(Environment.DIRECTORY_MOVIES), "Clips").apply { mkdirs() }
            val to = File(dir, name)
            file.copyTo(to, overwrite = true)
            return FileProvider.getUriForFile(context, context.packageName + ".files", to)
        }
        val values = ContentValues().apply {
            put(MediaStore.Video.Media.DISPLAY_NAME, name)
            put(MediaStore.Video.Media.MIME_TYPE, "video/mp4")
            put(MediaStore.Video.Media.RELATIVE_PATH, Environment.DIRECTORY_MOVIES + "/Clips")
            put(MediaStore.Video.Media.IS_PENDING, 1)
        }
        val uri = context.contentResolver.insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, values)!!
        try {
            context.contentResolver.openOutputStream(uri)!!.use { out -> file.inputStream().use { it.copyTo(out) } }
        } catch (e: Throwable) {
            context.contentResolver.delete(uri, null, null)
            throw e
        }
        context.contentResolver.update(uri, ContentValues().apply { put(MediaStore.Video.Media.IS_PENDING, 0) }, null, null)
        return uri
    }
}
