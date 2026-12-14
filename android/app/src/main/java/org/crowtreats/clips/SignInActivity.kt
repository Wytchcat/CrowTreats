package org.crowtreats.clips

import android.annotation.SuppressLint
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.WindowManager
import android.webkit.CookieManager
import android.webkit.WebResourceRequest
import android.webkit.WebStorage
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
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
            SignIn.put(cookies)
            setResult(RESULT_OK)
            finish()
        }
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
        const val PAGE = "https://accounts.google.com/ServiceLogin?service=youtube&continue=https%3A%2F%2Fwww.youtube.com%2F"
    }
}
