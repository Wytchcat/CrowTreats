package org.crowtreats.clips

import android.annotation.SuppressLint
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.WindowManager
import android.webkit.CookieManager
import android.webkit.URLUtil
import android.webkit.WebResourceRequest
import android.webkit.WebStorage
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity

/**
 * YouTube's sign-in page, inside the app. Nothing is kept: cookies and site data are wiped when the page opens and
 * again when it closes. It is the app's only web page, so wiping everything is safe.
 */
class SignInActivity : AppCompatActivity() {
    private lateinit var page: WebView
    private val handler = Handler(Looper.getMainLooper())
    private val look = object : Runnable {
        override fun run() {
            val cookies = SignIn.jar(CookieManager.getInstance().getCookie("https://www.youtube.com"))
            if (cookies == null) {
                handler.postDelayed(this, 1000)
                return
            }
            if (studio) {
                openStudio()
                return
            }
            SignIn.put(cookies)
            setResult(RESULT_OK)
            finish()
        }
    }

    private val studio by lazy { intent.getBooleanExtra(STUDIO, false) }

    /** Signed in: on to Studio, asked for as a desktop would, which is the page that has the Download choice. */
    private fun openStudio() {
        val s = page.settings
        s.userAgentString = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36"
        s.useWideViewPort = true
        s.loadWithOverviewMode = true
        s.builtInZoomControls = true
        s.displayZoomControls = false
        findViewById<TextView>(R.id.signInNote).setText(R.string.studio_note)
        page.loadUrl("https://studio.youtube.com/")
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)      // no screenshots of the sign-in
        setContentView(R.layout.sign_in)
        findViewById<Button>(R.id.signInCancel).setOnClickListener { finish() }
        SignIn.take()
        page = findViewById(R.id.signInPage)
        page.settings.javaScriptEnabled = true
        page.settings.domStorageEnabled = true
        page.settings.allowFileAccess = false
        page.settings.allowContentAccess = false
        page.webViewClient = object : WebViewClient() {
            // only secure web pages: no other apps, files or plain http
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) = request.url.scheme != "https"
        }
        if (studio) page.setDownloadListener { url, agent, disposition, mime, _ ->
            val cookie = CookieManager.getInstance().getCookie(url).orEmpty()
            SignIn.offer(SignIn.Offer(url, cookie, agent, URLUtil.guessFileName(url, disposition, mime)))
            setResult(RESULT_OK)
            finish()
        }
        SignIn.takeOffer()
        wipe { page.loadUrl(PAGE) }
        handler.postDelayed(look, 1000)
    }

    private fun wipe(then: () -> Unit = {}) {
        WebStorage.getInstance().deleteAllData()
        page.clearCache(true)
        page.clearFormData()
        page.clearHistory()
        CookieManager.getInstance().removeAllCookies { then() }
    }

    override fun onDestroy() {
        handler.removeCallbacks(look)
        page.stopLoading()
        wipe()
        CookieManager.getInstance().flush()
        page.destroy()
        super.onDestroy()
    }

    companion object {
        const val STUDIO = "studio"
        const val PAGE = "https://accounts.google.com/ServiceLogin?service=youtube&continue=https%3A%2F%2Fwww.youtube.com%2F"
    }
}
