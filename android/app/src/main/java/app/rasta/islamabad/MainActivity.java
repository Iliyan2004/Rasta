package app.rasta.islamabad;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.PictureInPictureParams;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.util.Rational;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.JsPromptResult;
import android.webkit.JsResult;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;
import java.util.Collections;
import java.util.Locale;
import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Rasta for Android. The routing engine and the whole country are inside the app; the screens (web/) are shown in a web view that talks
 * to the engine on this phone. This class is what App/RastaApp.swift, MapScreen.swift, Bridge.swift and RideShow.swift are on the iPhone:
 * it gives the screens the phone's location, voice, sharing and reminders. The page's side is web/native.js.
 */
public final class MainActivity extends Activity implements LocationListener {
    private static final String HOME = "http://127.0.0.1:8765/";       // the port is fixed: saved places belong to this address
    private static final int ASK_PLACE = 1, ASK_NOTES = 2;

    private final Handler clock = new Handler(Looper.getMainLooper());
    private FrameLayout whole;
    private WebView page;
    private View small;                                                // the small window over other apps
    private LinearLayout wait;
    private Voice voice;
    private boolean voiceKnown, started, tiny, front = true, asked, floating, listening;
    private AlertDialog dialog;                                        // a question of the page
    private LocationManager location;
    private Location lastFix;
    private Guide guide;
    private Ride shown, drawn;
    private long shownAt;
    private int unanswered;
    private final Login login = new Login();
    private String signed;                                             // Google's answer, until the page is awake to hear it
    private double top, bottom, keys;                                  // what the phone's bars and keyboard cover, in CSS pixels

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (Build.VERSION.SDK_INT >= 28) getWindow().getAttributes().layoutInDisplayCutoutMode = Build.VERSION.SDK_INT >= 30
            ? WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS : WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
        if (Build.VERSION.SDK_INT >= 29) getWindow().setNavigationBarContrastEnforced(false);
        location = getSystemService(LocationManager.class);
        whole = new FrameLayout(this);
        whole.setBackgroundColor(getColor(R.color.launch));
        whole.setOnApplyWindowInsetsListener((v, i) -> { insets(i); return i; });
        setContentView(whole);
        if (Build.VERSION.SDK_INT >= 30) getWindow().setDecorFitsSystemWindows(false);
        else whole.setSystemUiVisibility(View.SYSTEM_UI_FLAG_LAYOUT_STABLE | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
        bars((getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES);

        small = new View(this) {
            @Override protected void onDraw(Canvas c) {
                c.drawColor(Ride.INK);
                if (drawn == null) return;
                float k = Math.min(getWidth() / (float) Ride.WIDE, getHeight() / (float) Ride.HIGH);
                c.translate((getWidth() - Ride.WIDE * k) / 2, (getHeight() - Ride.HIGH * k) / 2);
                c.scale(k, k);
                drawn.draw(c, MainActivity.this);
            }
        };
        small.setVisibility(View.GONE);
        whole.addView(small, new FrameLayout.LayoutParams(-1, -1));

        voice = new Voice(this, () -> { voiceKnown = true; changed(); });
        clock.postDelayed(() -> { voiceKnown = true; changed(); }, 4000);          // a phone without any voice must start too
        Engine.listener = this::changed;
        Engine.start(this);
        changed();
        clock.postDelayed(this::check, 4000);
        clock.postDelayed(this::pretend, 1000);
    }

    // ---------------------------------------------------------------- starting
    /** The engine or the voice got further: the waiting screen, what went wrong, or the page. */
    private void changed() {
        if (isDestroyed()) return;
        if (Engine.ready && voiceKnown && !tooOld()) {
            if (page == null) { if (wait != null) { whole.removeView(wait); wait = null; } open(); }
            return;
        }
        String problem = Engine.problem != null ? Engine.problem : tooOld() ? "The map needs a newer \"Android System WebView\". Update it in the Play Store (and Chrome too), then open Rasta again." : null;
        boolean wrong = problem != null;
        if (wait == null) {
            wait = new LinearLayout(this);
            wait.setOrientation(LinearLayout.VERTICAL);
            wait.setGravity(Gravity.CENTER);
            int edge = dp(32);
            wait.setPadding(edge, edge, edge, edge);
            TextView name = new TextView(this), note = new TextView(this);
            name.setGravity(Gravity.CENTER); note.setGravity(Gravity.CENTER);
            name.setTextColor(getColor(R.color.words)); note.setTextColor(getColor(R.color.words));
            name.setTextSize(44); name.setTypeface(Typeface.DEFAULT_BOLD); name.setText("Rasta");
            note.setTextSize(14); note.setAlpha(.7f); note.setPadding(0, dp(16), 0, 0); note.setTextIsSelectable(true);
            ProgressBar turning = new ProgressBar(this);
            wait.addView(name);
            wait.addView(turning, new LinearLayout.LayoutParams(dp(28), dp(28)));
            wait.addView(note);
            whole.addView(wait, new FrameLayout.LayoutParams(-1, -1));
        }
        if (wrong) { ((TextView) wait.getChildAt(0)).setText("Rasta could not start"); ((TextView) wait.getChildAt(0)).setTextSize(20); wait.getChildAt(1).setVisibility(View.GONE); }
        ((TextView) wait.getChildAt(2)).setText(wrong ? problem : Engine.percent >= 0 ? "Getting the map ready, only this once: " + Engine.percent + " %" : "");
    }

    /** The screens need Chromium 105 or later. Android updates it through the Play Store. */
    private boolean tooOld() {
        try { return Integer.parseInt(WebViewCompat.getCurrentWebViewPackage(this).versionName.split("\\.")[0]) < 105; } catch (Exception e) { return false; }
    }

    @SuppressLint({"SetJavaScriptEnabled", "JavascriptInterface"})
    private void open() {
        try (java.io.InputStream test = getAssets().open("test")) { WebView.setWebContentsDebuggingEnabled(true); } catch (java.io.IOException e) { /* not a test build */ }
        WebView view = new WebView(this);
        WebSettings s = view.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setTextZoom(100);
        s.setSupportZoom(false);
        s.setAllowFileAccess(false);
        s.setMediaPlaybackRequiresUserGesture(false);
        view.setBackgroundColor(getColor(R.color.launch));
        view.setOverScrollMode(View.OVER_SCROLL_NEVER);
        view.setVerticalScrollBarEnabled(false);
        view.setHorizontalScrollBarEnabled(false);
        view.addJavascriptInterface(new Object() {
            @JavascriptInterface public void post(String message) { clock.post(() -> { if (view == page) receive(message); }); }
        }, "RastaPhone");
        // Told to the page before it loads: the phone answers under the name the page knows, and which voices there are.
        String hello = "window.webkit={messageHandlers:{rasta:{postMessage:m=>RastaPhone.post(JSON.stringify(m))}}};window.RASTA={urdu:" + voice.has("ur") + ",hindi:" + voice.has("hi") + "};";
        boolean early = WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT);
        if (early) WebViewCompat.addDocumentStartJavaScript(view, hello, Collections.singleton("http://127.0.0.1:8765"));
        view.setWebViewClient(new WebViewClient() {
            @Override public void onPageStarted(WebView v, String url, Bitmap icon) { if (!early) v.evaluateJavascript(hello, null); }
            @Override public void onPageFinished(WebView v, String url) { cover(); }
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                Uri u = r.getUrl();
                if ("127.0.0.1".equals(u.getHost()) || "about".equals(u.getScheme()) || "blob".equals(u.getScheme())) return false;
                if (r.isForMainFrame()) out(u);                                     // phone numbers, web sites
                return true;
            }
            @Override public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (r.isForMainFrame()) new Thread(() -> { Engine.serve(); clock.postDelayed(() -> { if (v == page) v.loadUrl(HOME); }, 500); }).start();
            }
            @Override public boolean onRenderProcessGone(WebView v, RenderProcessGoneDetail d) { if (v == page) renew(); return true; }     // a drive under way resumes by itself
        });
        view.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onJsAlert(WebView v, String url, String text, JsResult r) {
                ask(new AlertDialog.Builder(MainActivity.this).setMessage(text).setPositiveButton("OK", (d, w) -> r.confirm()).setOnCancelListener(d -> r.cancel())); return true; }
            @Override public boolean onJsConfirm(WebView v, String url, String text, JsResult r) {
                ask(new AlertDialog.Builder(MainActivity.this).setMessage(text).setNegativeButton("Cancel", (d, w) -> r.cancel()).setPositiveButton("OK", (d, w) -> r.confirm()).setOnCancelListener(d -> r.cancel())); return true; }
            @Override public boolean onJsPrompt(WebView v, String url, String text, String old, JsPromptResult r) {
                EditText in = new EditText(MainActivity.this);
                in.setText(old); in.setSingleLine(); in.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
                FrameLayout room = new FrameLayout(MainActivity.this);
                room.setPadding(dp(20), dp(8), dp(20), 0);
                room.addView(in);
                ask(new AlertDialog.Builder(MainActivity.this).setTitle(text).setView(room).setNegativeButton("Cancel", (d, w) -> r.cancel())
                    .setPositiveButton("OK", (d, w) -> r.confirm(in.getText().toString())).setOnCancelListener(d -> r.cancel()));
                return true;
            }
        });
        page = view;
        unanswered = 0;
        whole.addView(view, 0, new FrameLayout.LayoutParams(-1, -1));
        whole.requestApplyInsets();
        view.loadUrl(HOME);
        if (!front) sleep(true);
    }

    private void renew() {
        WebView old = page;
        page = null;
        if (dialog != null) dialog.dismiss();                               // its page is gone
        whole.removeView(old);
        old.destroy();
        open();
    }

    private void ask(AlertDialog.Builder box) {
        box.setOnDismissListener(d -> { dialog = null; unanswered = 0; });
        dialog = box.show();
    }

    private void out(Uri u) {
        try { startActivity(new Intent("tel".equals(u.getScheme()) ? Intent.ACTION_DIAL : Intent.ACTION_VIEW, u)); } catch (Exception e) { Log.w("Rasta", "nothing opens " + u.getScheme()); }
    }

    private int dp(float n) { return Math.round(n * getResources().getDisplayMetrics().density); }
    private void js(String code) { if (page != null) page.evaluateJavascript(code, null); }

    // ---------------------------------------------------------------- the edges of the screen
    private void insets(WindowInsets i) {
        float d = getResources().getDisplayMetrics().density;
        int l, r, t, b, k;
        if (Build.VERSION.SDK_INT >= 30) {
            Insets bars = i.getInsets(WindowInsets.Type.systemBars()), notch = i.getInsets(WindowInsets.Type.displayCutout());
            l = bars.left; r = bars.right; t = Math.max(bars.top, notch.top); b = bars.bottom; k = i.getInsets(WindowInsets.Type.ime()).bottom;
        } else {
            l = i.getSystemWindowInsetLeft(); r = i.getSystemWindowInsetRight(); t = i.getSystemWindowInsetTop();
            b = i.getStableInsetBottom(); k = i.getSystemWindowInsetBottom() > b ? i.getSystemWindowInsetBottom() : 0;
        }
        top = t / d; bottom = b / d; keys = k / d;
        if (page != null) {
            FrameLayout.LayoutParams p = (FrameLayout.LayoutParams) page.getLayoutParams();
            if (p.leftMargin != l || p.rightMargin != r) { p.leftMargin = l; p.rightMargin = r; page.setLayoutParams(p); }
        }
        cover();
    }

    /** Tells the page what the bars cover; and the keyboard, where the web view does not notice it by itself (home.js: --kb). */
    private void cover() {
        js(String.format(Locale.US, "(()=>{if(!document.documentElement)return;const s=document.documentElement.style;s.setProperty('--top','max(12px,%.1fpx)');s.setProperty('--bot','max(14px,%.1fpx)');const k=%.1f;"
            + "clearTimeout(window.rastaKeys);window.rastaKeys=setTimeout(()=>{const v=window.visualViewport;if(v&&innerHeight-v.height<k*.5)s.setProperty('--kb',k+'px');else if(!k)s.setProperty('--kb','0px')},350)})()", top, bottom, keys));
    }

    private void bars(boolean dark) {
        View v = getWindow().getDecorView();
        int light = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR, now = v.getSystemUiVisibility();
        v.setSystemUiVisibility(dark ? now & ~light : now | light);
        whole.setBackgroundColor(Color.parseColor(dark ? "#0D1323" : "#F3F3F8"));
    }

    // ---------------------------------------------------------------- on the screen, or behind another app
    @Override protected void onStart() { super.onStart(); started = true; look(); }
    @Override protected void onStop() { super.onStop(); started = false; look(); }
    @Override public void onPictureInPictureModeChanged(boolean in, Configuration c) { super.onPictureInPictureModeChanged(in, c); tiny = in; look(); }

    /** Is Rasta on the screen? If not, the page sleeps and Guide speaks the turns. */
    private void look() {
        small.setVisibility(tiny ? View.VISIBLE : View.GONE);
        boolean now = started && !tiny;
        if (now == front) return;
        if (now) new Thread(() -> { Engine.serve(); clock.post(() -> { if (started && !tiny && !front) { front = true; sides(); } }); }).start();
        else { front = false; sides(); }
    }

    private void sides() {
        unanswered = 0;
        sleep(!front);
        if (guide != null) update(true);
        if (!front) { if (guide == null) stopLocation(); return; }
        if (guide != null) js(guide.demo ? "Nav.simTo && Nav.simTo(" + guide.metres + ")" : "Object.assign(Pace, {near: " + guide.near + ", far: " + guide.far + ", moved: " + guide.moved
            + "}); if (Nav.active && " + guide.kept + ") Nav.kept = {route: Nav.route, at: " + guide.kept + "}");
        if (asked) locate();
        if (signed != null) { js(signed); signed = null; }
        login.returned();
        if (lastFix != null) send(lastFix);
    }

    private void sleep(boolean on) {
        if (page == null) return;
        if (on) { page.onPause(); page.pauseTimers(); } else { page.resumeTimers(); page.onResume(); }
    }

    /** The map can lock up inside the web view, where the page can't help itself: after 16 s without an answer it is replaced. */
    private void check() {
        clock.postDelayed(this::check, 4000);
        if (!front || page == null || dialog != null || !hasWindowFocus()) { unanswered = 0; return; }
        if (unanswered >= 4) {
            unanswered = 0;
            // all pages of an app share one process, so a new page would hang as well: end that process, onRenderProcessGone makes the new page
            if (Build.VERSION.SDK_INT >= 29 && page.getWebViewRenderProcess() != null && page.getWebViewRenderProcess().terminate()) return;
            renew();
            return;
        }
        unanswered++;
        WebView asked = page;
        page.evaluateJavascript("1", x -> { if (asked == page) unanswered = 0; });
    }

    /** A demo drive goes on behind other apps. */
    private void pretend() {
        clock.postDelayed(this::pretend, 1000);
        if (front || guide == null || !guide.demo) return;
        Guide.Say say = guide.pretend(1);
        if (say != null) voice.say(say.text, say.lang);
        update(false);
    }

    @Override protected void onUserLeaveHint() { super.onUserLeaveHint(); if (Build.VERSION.SDK_INT < 31) shrink(); }
    @SuppressWarnings("deprecation") @Override public void onBackPressed() { if (!shrink()) moveTaskToBack(true); }

    private boolean pip() { return getPackageManager().hasSystemFeature(PackageManager.FEATURE_PICTURE_IN_PICTURE); }
    private PictureInPictureParams.Builder window() { return new PictureInPictureParams.Builder().setAspectRatio(new Rational(Ride.WIDE, Ride.HIGH)); }
    private boolean shrink() {
        if (!floating || guide == null || !pip()) return false;
        try { return enterPictureInPictureMode(window().build()); } catch (Exception e) { Log.w("Rasta", "no small window", e); return false; }
    }

    // ---------------------------------------------------------------- what the page asks for
    private void receive(String message) {
        try {
            JSONObject m = new JSONObject(message);
            switch (m.optString("what")) {
                case "locate": locate(); break;
                case "drive": drive(m.optJSONObject("route")); break;
                case "at": if (front && guide != null && guide.demo && m.has("s")) {
                    JSONArray p = m.optJSONArray("pace");
                    if (p != null && p.length() == 2) guide.setPace(p.optDouble(0), p.optDouble(1));
                    guide.reach(m.optDouble("s"));
                    update(false);
                } break;
                case "times": if (guide != null) { guide.setTimes(m.optJSONArray("times")); update(false); } break;
                case "speak": if (front && !m.isNull("text")) voice.say(m.optString("text"), m.optString("lang", "en-GB")); break;
                case "share": share(m); break;
                case "login": if (!m.isNull("client")) signIn(m.optString("client")); break;
                case "remind": remind(m); break;
                case "theme": bars(m.optBoolean("dark")); break;
                default: break;
            }
        } catch (Exception e) { Log.w("Rasta", "message", e); }
    }

    private void share(JSONObject m) {
        String text = m.isNull("text") ? "" : m.optString("text"), url = m.isNull("url") ? "" : m.optString("url");
        String all = (text + "\n" + url).trim();
        if (!all.isEmpty()) startActivity(Intent.createChooser(new Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, all), null));
    }

    private void signIn(String client) {
        login.start(client, u -> startActivity(new Intent(Intent.ACTION_VIEW, u).addCategory(Intent.CATEGORY_BROWSABLE)), (proof, error) -> {
            try { signed = "Native.signed(" + new JSONObject().put(proof != null ? "proof" : "error", proof != null ? proof : error) + "); 0"; } catch (org.json.JSONException e) { return; }
            if (front) { js(signed); signed = null; }
        });
    }

    @Override protected void onNewIntent(Intent i) { super.onNewIntent(i); login.back(i.getData()); }

    private void remind(JSONObject m) {
        String text = m.isNull("text") ? null : m.optString("text");
        if (text != null) askNotes();
        Reminder.set(this, (long) (m.optDouble("at", 0) * 1000), text);
    }

    private void askNotes() {
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED)
            requestPermissions(new String[] {Manifest.permission.POST_NOTIFICATIONS}, ASK_NOTES);
    }

    /** A drive starts (route) or ends (null): keep the screen on, and location running behind other apps. */
    private void drive(JSONObject route) {
        guide = Guide.of(route);
        if (guide != null) getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON); else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        floating = guide != null && route.optBoolean("window", true);
        if (Build.VERSION.SDK_INT >= 31 && pip()) setPictureInPictureParams(window().setAutoEnterEnabled(floating).setSeamlessResizeEnabled(false).build());
        if (guide != null) { shown = null; askNotes(); card(); update(true); } else { shown = drawn = null; DriveService.stop(this); }
        locate();
    }

    private void card() { if (guide != null && allowed()) DriveService.start(this, guide.ride()); }

    private void update(boolean now) {
        Ride r = guide.ride();
        if (!r.equals(drawn)) { drawn = r; if (tiny) small.invalidate(); }
        long t = System.currentTimeMillis();
        // nobody sees the card while the app is on the screen, so it is refreshed less often there
        if (r.equals(shown) || !(now || !r.sameTurn(shown) || t - shownAt > (front ? 15_000 : 900))) return;
        shown = r;
        shownAt = t;
        if (DriveService.up) DriveService.show(this, r); else DriveService.ride = r;
    }

    // ---------------------------------------------------------------- where you are
    private boolean allowed() {
        return checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED || checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED;
    }

    private void locate() {
        if (!allowed()) {
            if (!asked) explain();
            return;
        }
        asked = true;
        if (!listening) {
            listening = true;
            boolean fused = Build.VERSION.SDK_INT >= 31 && location.hasProvider(LocationManager.FUSED_PROVIDER);
            for (String from : fused ? new String[] {LocationManager.FUSED_PROVIDER, LocationManager.GPS_PROVIDER} : new String[] {LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER}) try {
                if (Build.VERSION.SDK_INT >= 31) location.requestLocationUpdates(from, new android.location.LocationRequest.Builder(1000).setQuality(android.location.LocationRequest.QUALITY_HIGH_ACCURACY).build(), getMainExecutor(), this);
                else location.requestLocationUpdates(from, 1000, 0, this);
                Location old = location.getLastKnownLocation(from);
                if (old != null && lastFix == null) lastFix = old;
            } catch (SecurityException | IllegalArgumentException e) { Log.w("Rasta", "no " + from + ": " + e.getMessage()); }
        }
        if (front && lastFix != null) send(lastFix);                    // it may have come before the page was there
    }

    /** iOS says in its question what the location is used for; Android's question has no room for that, so Rasta says it first, when anything is shared at all. */
    private void explain() {
        if (page == null) return;
        page.evaluateJavascript("!!(window.CFG && CFG.carpool)", shares -> {
            if (asked || dialog != null || isFinishing()) return;
            if (!"true".equals(shares)) { askPlace(); return; }
            ask(new AlertDialog.Builder(this).setMessage("Rasta shows where you are, guides you along the route and learns how fast the roads really are. While Rasta is open, road speeds and your position are shared without your name, for live traffic. You can switch that off under You.")
                .setCancelable(false).setPositiveButton("Continue", (d, w) -> askPlace()));
        });
    }

    private void askPlace() {
        asked = true;
        requestPermissions(new String[] {Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION}, ASK_PLACE);
    }

    private void stopLocation() { if (listening) { listening = false; location.removeUpdates(this); } }

    @Override public void onRequestPermissionsResult(int what, String[] names, int[] answers) {
        if (what == ASK_PLACE && allowed()) { locate(); card(); }
        if (what == ASK_NOTES && guide != null && DriveService.up) DriveService.show(this, guide.ride());
    }

    @Override public void onLocationChanged(Location fix) {
        if (!fix.hasAccuracy()) return;
        // two sources: a coarse position never replaces a good one that is only seconds old
        if (lastFix != null && !fix.getProvider().equals(lastFix.getProvider())) {
            double age = (fix.getElapsedRealtimeNanos() - lastFix.getElapsedRealtimeNanos()) / 1e9;
            if (age < 5 && fix.getAccuracy() >= lastFix.getAccuracy() || age < .5) return;
        }
        lastFix = fix;
        Guide.Say say = null;
        if (guide != null && !guide.demo) { say = guide.move(fix); update(false); }
        if (front) send(fix); else if (say != null) voice.say(say.text, say.lang);
    }
    @Override public void onProviderDisabled(String p) {}
    @Override public void onProviderEnabled(String p) {}
    @Override public void onStatusChanged(String p, int s, Bundle b) {}

    private void send(Location f) {
        boolean moving = f.hasSpeed() && f.getSpeed() > 1 && f.hasBearing();
        js("typeof Native === \"object\" && Native.fix({lat: " + f.getLatitude() + ", lon: " + f.getLongitude() + ", accuracy: " + f.getAccuracy() + ", heading: " + (moving ? "" + f.getBearing() : "null")
            + ", speed: " + (f.hasSpeed() ? "" + f.getSpeed() : "null") + "})");
    }

    @Override protected void onDestroy() {
        clock.removeCallbacksAndMessages(null);
        Engine.listener = null;
        stopLocation();
        guide = null;
        DriveService.stop(this);
        voice.close();
        if (page != null) { page.resumeTimers(); whole.removeView(page); page.destroy(); page = null; }
        super.onDestroy();
    }
}
