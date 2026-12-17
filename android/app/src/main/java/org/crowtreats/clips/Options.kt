package org.crowtreats.clips

import android.text.InputType
import android.view.View
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.CheckBox
import android.widget.EditText
import android.widget.GridLayout
import android.widget.LinearLayout
import android.widget.Spinner
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import org.json.JSONObject

/** The same choices the PC window has: kind of video, lengths, how many, spread and weights. */
class Options(private val screen: AppCompatActivity) {
    private val preset = screen.findViewById<Spinner>(R.id.preset)
    private val min = screen.findViewById<EditText>(R.id.minLen)
    private val max = screen.findViewById<EditText>(R.id.maxLen)
    private val count = screen.findViewById<EditText>(R.id.count)
    private val spread = screen.findViewById<CheckBox>(R.id.spread)
    private val weights = linkedMapOf<String, EditText>()
    private var presets = JSONObject()
    /** Told once the presets are in, when the options can be read. */
    var onReady: (() -> Unit)? = null

    /** Kept while the app runs, so turning the phone keeps what was typed. */
    private companion object {
        var kept: JSONObject? = null
    }

    init {
        val app = screen.applicationContext
        Thread {
            val got = JSONObject(Engine.get(app).callAttr("defaults").toString())
            screen.runOnUiThread { fill(got.getJSONObject("presets")) }
        }.start()
    }

    private fun fill(all: JSONObject) {
        presets = all
        val grid = screen.findViewById<GridLayout>(R.id.weights)
        grid.removeAllViews()
        weights.clear()
        for (name in presets.getJSONObject("everything").keys().asSequence()) {
            val cell = LinearLayout(screen).apply { orientation = LinearLayout.VERTICAL }
            cell.addView(TextView(screen).apply { text = name.replaceFirstChar { it.uppercase() } })
            val box = EditText(screen).apply {
                inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL
                setEms(4)
                tag = "weight_$name"
            }
            cell.addView(box)
            grid.addView(cell)
            weights[name] = box
        }
        val names = presets.keys().asSequence().toList()
        val adapter = ArrayAdapter(screen, android.R.layout.simple_spinner_item, names)
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
        preset.adapter = adapter
        preset.setSelection(names.indexOf("everything"), false)
        use("everything")
        kept?.let { restore(it, names) }
        preset.post { onReady?.invoke() }
        var shown = preset.selectedItemPosition
        preset.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) {
                if (position != shown) use(names[position])     // only a real change replaces typed weights
                shown = position
            }

            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }
    }

    private fun restore(o: JSONObject, names: List<String>) {
        preset.setSelection(names.indexOf(o.getString("preset")).coerceAtLeast(0), false)
        min.setText(o.getString("min_len"))
        max.setText(o.getString("max_len"))
        count.setText(o.getString("count"))
        spread.isChecked = o.getBoolean("spread")
        setWeights(o.getJSONObject("weights"))
    }

    private fun use(name: String) = setWeights(presets.getJSONObject(name))

    fun setWeights(w: JSONObject) {
        for ((name, box) in weights) {
            if (w.has(name)) box.setText(w.getDouble(name).toBigDecimal().stripTrailingZeros().toPlainString())
        }
    }

    /** What to pass to the engine, or null if something typed is not a number. */
    fun read(): JSONObject? {
        val w = JSONObject()
        for ((name, box) in weights) w.put(name, box.text.toString().toDoubleOrNull() ?: return null)
        val lo = min.text.toString().toDoubleOrNull() ?: return null
        val hi = max.text.toString().toDoubleOrNull() ?: return null
        val n = count.text.toString().toIntOrNull() ?: return null
        val chosen = preset.selectedItem as String? ?: return null
        return JSONObject().put("preset", chosen).put("weights", w).put("min_len", lo)
            .put("max_len", hi).put("count", n).put("spread", spread.isChecked).also { kept = it }
    }
}
