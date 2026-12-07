package uz.autopark.app;

import android.app.Activity;
import android.content.ContentValues;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.hardware.biometrics.BiometricManager;
import android.hardware.biometrics.BiometricPrompt;
import android.os.CancellationSignal;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.MediaStore;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import org.json.JSONObject;

/**
 * Приложение «Автопарк»: открывает панель управления с сервера Шавката.
 * Адрес сервера вводится при первом запуске и хранится в телефоне.
 */
public class MainActivity extends Activity {
    private static final int PICK_FILES = 1;
    private static final String SETUP = "file:///android_asset/setup.html";

    private WebView web;
    private SharedPreferences prefs;
    private ValueCallback<Uri[]> fileCallback;
    private Uri cameraUri;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setStatusBarColor(Color.parseColor("#0a2a68"));
        prefs = getSharedPreferences("autopark", MODE_PRIVATE);

        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(true);
        s.setMediaPlaybackRequiresUserGesture(true);
        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false);

        web.addJavascriptInterface(new Bridge(), "Android");
        web.setWebViewClient(new Client());
        web.setWebChromeClient(new Chrome());
        setContentView(web);

        String url = prefs.getString("url", "");
        if (url.isEmpty()) {
            // Адрес сервера встроен в приложение — вводить его не нужно
            url = normalize(getString(R.string.server_url));
            prefs.edit().putString("url", url).apply();
        }
        if (savedInstanceState != null) web.restoreState(savedInstanceState);
        else web.loadUrl(url.isEmpty() ? SETUP : url);
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }

    @Override
    protected void onPause() {
        super.onPause();
        CookieManager.getInstance().flush();
    }

    static String normalize(String url) {
        url = url == null ? "" : url.trim();
        while (url.endsWith("/")) url = url.substring(0, url.length() - 1);
        if (url.isEmpty()) return "";
        if (!url.startsWith("http://") && !url.startsWith("https://")) url = "https://" + url;
        return url;
    }

    /** Методы, доступные странице: window.Android.* */
    private class Bridge {
        @JavascriptInterface
        public String getUrl() {
            return prefs.getString("url", "");
        }

        @JavascriptInterface
        public void saveUrl(String url) {
            final String u = normalize(url);
            if (u.isEmpty()) return;
            prefs.edit().putString("url", u).apply();
            runOnUiThread(() -> { web.clearHistory(); web.loadUrl(u); });
        }

        // ---------- Отпечаток пальца / лицо ----------
        @JavascriptInterface
        @SuppressWarnings("deprecation")
        public boolean bioAvailable() {
            if (Build.VERSION.SDK_INT < 28) return false;
            if (Build.VERSION.SDK_INT == 28) {
                // Android 9: BiometricManager ещё нет — проверяем отпечаток напрямую
                try {
                    android.hardware.fingerprint.FingerprintManager fm =
                            getSystemService(android.hardware.fingerprint.FingerprintManager.class);
                    return fm != null && fm.isHardwareDetected() && fm.hasEnrolledFingerprints();
                } catch (Exception e) {
                    return false;
                }
            }
            BiometricManager bm = getSystemService(BiometricManager.class);
            if (bm == null) return false;
            if (Build.VERSION.SDK_INT >= 30) {
                // Отпечаток или лицо (на Samsung лицо считается «слабой» биометрией)
                return bm.canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_WEAK) == BiometricManager.BIOMETRIC_SUCCESS;
            }
            return bm.canAuthenticate() == BiometricManager.BIOMETRIC_SUCCESS;
        }

        @JavascriptInterface
        public boolean hasBioKey() {
            return !prefs.getString(bioPref(), "").isEmpty();
        }

        @JavascriptInterface
        public void clearBio() {
            prefs.edit().remove(bioPref()).apply();
        }

        /** Подтверждает отпечаток и сохраняет ключ в телефоне. Ответ: window.onBioEnroll(true|false) */
        @JavascriptInterface
        public void bioEnroll(final String key, final String title, final String cancel) {
            runOnUiThread(() -> askBio(title, cancel, (ok, why) -> {
                if (ok && key != null && !key.isEmpty()) prefs.edit().putString(bioPref(), key).apply();
                js("window.onBioEnroll && window.onBioEnroll(" + (ok ? "true" : "false") + ", " + JSONObject.quote(why) + ")");
            }));
        }

        /** Спрашивает отпечаток и отдаёт сохранённый ключ странице. Ответ: window.onBio(key|null) */
        @JavascriptInterface
        public void bioUnlock(final String title, final String cancel) {
            runOnUiThread(() -> askBio(title, cancel, (ok, why) -> {
                String key = prefs.getString(bioPref(), "");
                js("window.onBio && window.onBio(" + (ok && !key.isEmpty() ? JSONObject.quote(key) : "null") + ")");
            }));
        }

        @JavascriptInterface
        public void changeUrl() {
            runOnUiThread(() -> web.loadUrl(SETUP));
        }

        @JavascriptInterface
        public void retry() {
            final String u = prefs.getString("url", "");
            runOnUiThread(() -> web.loadUrl(u.isEmpty() ? SETUP : u));
        }
    }

    private String bioPref() {
        return "bio_key|" + prefs.getString("url", "");
    }

    private void js(String code) {
        runOnUiThread(() -> web.evaluateJavascript(code, null));
    }

    private interface BioResult { void done(boolean ok, String why); }

    private void askBio(String title, String cancel, BioResult cb) {
        final boolean[] fired = {false};
        BioResult result = (ok, why) -> { if (!fired[0]) { fired[0] = true; cb.done(ok, why == null ? "" : why); } };
        if (Build.VERSION.SDK_INT < 28) { result.done(false, "Android 9+"); return; }
        try {
            BiometricPrompt.Builder builder = new BiometricPrompt.Builder(this)
                    .setTitle(title == null || title.isEmpty() ? "RentCar" : title)
                    .setNegativeButton(cancel == null || cancel.isEmpty() ? "Cancel" : cancel, getMainExecutor(),
                            (dialog, which) -> result.done(false, ""));
            if (Build.VERSION.SDK_INT >= 30) {
                builder.setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_WEAK);
            }
            BiometricPrompt prompt = builder.build();
            prompt.authenticate(new CancellationSignal(), getMainExecutor(), new BiometricPrompt.AuthenticationCallback() {
                @Override
                public void onAuthenticationSucceeded(BiometricPrompt.AuthenticationResult r) { result.done(true, ""); }

                @Override
                public void onAuthenticationError(int code, CharSequence msg) {
                    boolean cancelled = code == BiometricPrompt.BIOMETRIC_ERROR_USER_CANCELED
                            || code == BiometricPrompt.BIOMETRIC_ERROR_CANCELED;
                    result.done(false, cancelled ? "" : (msg == null ? "error " + code : msg.toString()));
                }
            });
        } catch (Exception e) {
            result.done(false, e.getMessage());
        }
    }

    private class Client extends WebViewClient {
        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
            Uri uri = req.getUrl();
            String scheme = uri.getScheme() == null ? "" : uri.getScheme();
            if (scheme.equals("file")) return false;
            String base = prefs.getString("url", "");
            if ((scheme.equals("http") || scheme.equals("https")) && !base.isEmpty()
                    && uri.toString().startsWith(base)) {
                return false;
            }
            // Звонки, Telegram и чужие сайты открываем в других приложениях
            try {
                Intent i = scheme.equals("tel") ? new Intent(Intent.ACTION_DIAL, uri) : new Intent(Intent.ACTION_VIEW, uri);
                startActivity(i);
            } catch (Exception ignored) { }
            return true;
        }

        @Override
        public void onReceivedError(WebView view, WebResourceRequest req, WebResourceError err) {
            if (req.isForMainFrame()) view.loadUrl(SETUP + "?error=1");
        }
    }

    private class Chrome extends WebChromeClient {
        @Override
        public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
            if (fileCallback != null) fileCallback.onReceiveValue(null);
            fileCallback = callback;

            Intent pick = new Intent(Intent.ACTION_GET_CONTENT);
            pick.addCategory(Intent.CATEGORY_OPENABLE);
            pick.setType("image/*");
            if (params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE) {
                pick.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
            }
            Intent chooser = Intent.createChooser(pick, "Фото");

            // Камера: снимок сохраняется в галерею телефона
            cameraUri = null;
            if (Build.VERSION.SDK_INT >= 29) {
                try {
                    ContentValues v = new ContentValues();
                    v.put(MediaStore.Images.Media.DISPLAY_NAME, "autopark_" + System.currentTimeMillis() + ".jpg");
                    v.put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg");
                    cameraUri = getContentResolver().insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, v);
                    Intent cam = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
                    cam.putExtra(MediaStore.EXTRA_OUTPUT, cameraUri);
                    cam.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
                    chooser.putExtra(Intent.EXTRA_INITIAL_INTENTS, new Intent[]{cam});
                } catch (Exception e) {
                    cameraUri = null;
                }
            }
            try {
                startActivityForResult(chooser, PICK_FILES);
            } catch (Exception e) {
                fileCallback = null;
                return false;
            }
            return true;
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != PICK_FILES || fileCallback == null) return;
        Uri[] result = null;
        if (resultCode == RESULT_OK) {
            if (data != null && data.getClipData() != null) {
                int n = data.getClipData().getItemCount();
                result = new Uri[n];
                for (int i = 0; i < n; i++) result[i] = data.getClipData().getItemAt(i).getUri();
            } else if (data != null && data.getData() != null) {
                result = new Uri[]{data.getData()};
            } else if (cameraUri != null) {
                result = new Uri[]{cameraUri};
            }
        }
        if (result == null && cameraUri != null) {
            try { getContentResolver().delete(cameraUri, null, null); } catch (Exception ignored) { }
        } else if (result != null && cameraUri != null && !cameraUri.equals(result[0])) {
            try { getContentResolver().delete(cameraUri, null, null); } catch (Exception ignored) { }
        }
        cameraUri = null;
        fileCallback.onReceiveValue(result);
        fileCallback = null;
    }

    @Override
    public void onBackPressed() {
        if (web != null && web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }
}
