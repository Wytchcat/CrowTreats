package org.crowtreats.clips

import android.content.Context
import android.view.View
import androidx.appcompat.app.AlertDialog

/** Every pop-up in the app comes from here, in the app's colours. Back or a tap outside means No. */
object Dialogs {
    fun ask(context: Context, title: String, text: String, yes: String, no: String, onYes: () -> Unit): AlertDialog =
        AlertDialog.Builder(context).setTitle(title).setMessage(text)
            .setPositiveButton(yes) { _, _ -> onYes() }.setNegativeButton(no, null).show()

    fun tell(context: Context, title: String, text: String): AlertDialog =
        AlertDialog.Builder(context).setTitle(title).setMessage(text).setPositiveButton(R.string.close, null).show()

    /** Tick any number of rows. */
    fun pick(context: Context, title: String, rows: List<String>, yes: String, no: String, already: List<Int> = emptyList(),
             onYes: (List<Int>) -> Unit): AlertDialog {
        val ticked = sortedSetOf<Int>().apply { addAll(already) }
        val selectAll = context.getString(R.string.select_all)
        val dialog = AlertDialog.Builder(context).setTitle(title)
            .setMultiChoiceItems(rows.toTypedArray(), BooleanArray(rows.size) { it in ticked }) { _, i, on -> if (on) ticked.add(i) else ticked.remove(i) }
            .setPositiveButton(yes) { _, _ -> onYes(ticked.toList()) }.setNegativeButton(no, null)
            .setNeutralButton(selectAll, null).show()
        // Select all / Clear all in one button; it must not close the box, so it is set after show()
        val button = dialog.getButton(AlertDialog.BUTTON_NEUTRAL)
        fun label() { button.text = if (ticked.size == rows.size) context.getString(R.string.clear_all) else selectAll }
        label()
        button.setOnClickListener {
            val on = ticked.size < rows.size
            ticked.clear()
            if (on) ticked.addAll(rows.indices)
            for (i in rows.indices) dialog.listView.setItemChecked(i, on)
            label()
        }
        return dialog
    }

    /** A small form, with two ways on. Back or a tap outside does neither. */
    fun form(context: Context, title: String, view: View, yes: String, other: String, onYes: () -> Unit, onOther: () -> Unit): AlertDialog =
        AlertDialog.Builder(context).setTitle(title).setView(view)
            .setPositiveButton(yes) { _, _ -> onYes() }.setNeutralButton(other) { _, _ -> onOther() }.show()

    /** Tap one row. */
    fun one(context: Context, title: String, rows: List<String>, no: String, onPick: (Int) -> Unit): AlertDialog =
        AlertDialog.Builder(context).setTitle(title).setItems(rows.toTypedArray()) { _, i -> onPick(i) }
            .setNegativeButton(no, null).show()

    fun licences(context: Context): AlertDialog =
        tell(context, context.getString(R.string.licences), listOf("About.txt", "LGPL-2.1.txt", "Caption-libraries.txt", "Apache-2.0.txt").joinToString("\n\n") { name ->
            context.assets.open("licences/$name").bufferedReader().use { it.readText() }
        })
}
