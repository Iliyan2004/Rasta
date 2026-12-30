package app.rasta.islamabad;

import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.util.Base64;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import org.json.JSONObject;

/**
 * Signing in with Google, as App/Login.swift does it. Google refuses to do it inside an app's own web page, so the phone's browser shows it;
 * Rasta never sees the password, only Google's signed note saying who it is, which the page hands to the shared server (web/cloud.js).
 */
final class Login {
    interface Answer { void of(String proof, String error); }
    interface Browser { void open(Uri page) throws Exception; }

    private final Handler main = new Handler(Looper.getMainLooper());
    private String client, back, secret, state;
    private Answer answer;                                             // set while the browser is open

    /** client: the client ID in data/map_config.json ("….apps.googleusercontent.com"). Its name backwards is the address Google comes back to (build.py puts it into the manifest). */
    void start(String client, Browser browser, Answer answer) {
        if (this.answer != null) end(null, "cancelled");
        String[] parts = client.split("\\.");
        StringBuilder scheme = new StringBuilder();
        for (int i = parts.length - 1; i >= 0; i--) scheme.append(parts[i]).append(i > 0 ? "." : "");
        this.client = client; this.answer = answer; back = scheme + ":/oauth2redirect"; secret = random(); state = random();
        try {
            browser.open(Uri.parse("https://accounts.google.com/o/oauth2/v2/auth").buildUpon().appendQueryParameter("client_id", client).appendQueryParameter("redirect_uri", back)
                .appendQueryParameter("response_type", "code").appendQueryParameter("scope", "openid email profile").appendQueryParameter("state", state)
                .appendQueryParameter("code_challenge", text(MessageDigest.getInstance("SHA-256").digest(secret.getBytes(StandardCharsets.US_ASCII)))).appendQueryParameter("code_challenge_method", "S256")
                .appendQueryParameter("prompt", "select_account").build());
        } catch (Exception e) { end(null, "no answer"); }
    }

    /** The browser came back with an answer. Anything that does not belong to the question asked last is ignored. */
    void back(Uri u) {
        if (answer == null || u == null || !u.toString().startsWith(back + "?") || !state.equals(u.getQueryParameter("state"))) return;
        String code = u.getQueryParameter("code");
        if (code == null) { end(null, "access_denied".equals(u.getQueryParameter("error")) ? "cancelled" : "refused"); return; }
        Answer mine = answer;
        answer = null;
        String form = new Uri.Builder().appendQueryParameter("client_id", client).appendQueryParameter("code", code).appendQueryParameter("code_verifier", secret)
            .appendQueryParameter("grant_type", "authorization_code").appendQueryParameter("redirect_uri", back).build().getEncodedQuery();
        new Thread(() -> {
            String proof = null, error = null;
            try {
                HttpURLConnection c = (HttpURLConnection) new URL("https://oauth2.googleapis.com/token").openConnection();
                c.setConnectTimeout(15_000); c.setReadTimeout(15_000); c.setDoOutput(true);
                c.setRequestProperty("Content-Type", "application/x-www-form-urlencoded");
                c.getOutputStream().write(form.getBytes(StandardCharsets.UTF_8));
                if (c.getResponseCode() == 200) proof = new JSONObject(read(c.getInputStream())).optString("id_token", null);
                if (proof == null) error = "refused";
                c.disconnect();
            } catch (java.io.IOException e) { error = "no internet"; } catch (org.json.JSONException e) { error = "refused"; }
            String p = proof, e = error;
            main.post(() -> mine.of(p, e));
        }).start();
    }

    /** Rasta is in front again without an answer: the browser was closed. */
    void returned() { Answer mine = answer; main.postDelayed(() -> { if (mine != null && mine == answer) end(null, "cancelled"); }, 1500); }

    private void end(String proof, String error) { Answer a = answer; answer = null; if (a != null) a.of(proof, error); }

    private static String read(InputStream in) throws java.io.IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] b = new byte[8192];
        for (int n; (n = in.read(b)) > 0; ) out.write(b, 0, n);
        return out.toString("UTF-8");
    }
    private static String text(byte[] b) { return Base64.encodeToString(b, Base64.URL_SAFE | Base64.NO_PADDING | Base64.NO_WRAP); }
    private static String random() { byte[] b = new byte[48]; new SecureRandom().nextBytes(b); return text(b); }
}
