package org.crowtreats.clips

import android.content.Context
import androidx.appcompat.app.AlertDialog

/** Every pop-up in the app comes from here, in the app's colours. Back or a tap outside means No. */
object Dialogs {
    fun ask(context: Context, title: String, text: String, yes: String, no: String, onYes: () -> Unit): AlertDialog =
        AlertDialog.Builder(context).setTitle(title).setMessage(text)
            .setPositiveButton(yes) { _, _ -> onYes() }.setNegativeButton(no, null).show()

    fun tell(context: Context, title: String, text: String): AlertDialog =
        AlertDialog.Builder(context).setTitle(title).setMessage(text).setPositiveButton(R.string.close, null).show()

    /** Tap one row. */
    fun one(context: Context, title: String, rows: List<String>, no: String, onPick: (Int) -> Unit): AlertDialog =
        AlertDialog.Builder(context).setTitle(title).setItems(rows.toTypedArray()) { _, i -> onPick(i) }
            .setNegativeButton(no, null).show()

    fun licences(context: Context): AlertDialog =
        tell(context, context.getString(R.string.licences), listOf("About.txt", "LGPL-2.1.txt", "Caption-libraries.txt", "Apache-2.0.txt").joinToString("\n\n") { name ->
            context.assets.open("licences/$name").bufferedReader().use { it.readText() }
        })
}
