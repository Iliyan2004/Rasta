package app.rasta.islamabad;

import android.location.Location;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Follows the drive while another app is in front, when the page is asleep: knows how far along the route you are and which
 * instruction is due. While Rasta is on the screen it only keeps count, so nothing is said twice. The same as App/Guide.swift.
 */
final class Guide {
    static final class Say {
        final String text, lang;
        Say(String text, String lang) { this.text = text; this.lang = lang; }
    }
    private static final class Prompt { double from, to; String key; Say say; }
    private static final class Turn { double at; String kind, road; }

    private final double[] lat, lon, along;            // along: metres from the start, per point
    private final List<Prompt> prompts = new ArrayList<>();
    private final List<Turn> turns = new ArrayList<>();
    private final Say lost;
    private final String to;
    private final Set<String> done = new HashSet<>();
    private double[][] times;                          // [metres, seconds from the start] of each step
    private int segment, astray;
    /** How fast you are against what the route expects, as in Pace in web/app.js: for the next 4 km, and for the rest. */
    double near = 1, far = 1;
    boolean moved;
    double kept;                                       // arrival, unix seconds; 0: not known yet
    private long last;
    private double still;
    /** A demo drive has no positions: the page says how far it is, and behind other apps it goes on at the expected speed. */
    final boolean demo;
    double metres;                                     // from the start

    static Guide of(JSONObject route) {
        JSONArray c = route == null ? null : route.optJSONArray("coords");
        return c == null || c.length() < 2 ? null : new Guide(route, c);
    }

    private Guide(JSONObject route, JSONArray coords) {
        int n = coords.length();
        lat = new double[n]; lon = new double[n]; along = new double[n];
        for (int i = 0; i < n; i++) {
            lat[i] = coords.optJSONArray(i).optDouble(0); lon[i] = coords.optJSONArray(i).optDouble(1);
            if (i > 0) along[i] = along[i - 1] + Math.hypot(x(i - 1, lon[i]), y(i - 1, lat[i]));
        }
        JSONArray says = route.optJSONArray("says"), list = route.optJSONArray("turns"), pace = route.optJSONArray("pace");
        for (int i = 0; says != null && i < says.length(); i++) {
            JSONObject p = says.optJSONObject(i);
            if (p == null || !p.has("at") || !p.has("end") || !p.has("key") || say(p) == null) continue;
            Prompt q = new Prompt();
            q.from = p.optDouble("at"); q.to = p.optDouble("end"); q.key = p.optString("key"); q.say = say(p);
            prompts.add(q);
        }
        for (int i = 0; list != null && i < list.length(); i++) {
            JSONObject t = list.optJSONObject(i);
            if (t == null || !t.has("at") || t.isNull("kind") || t.isNull("road")) continue;
            Turn u = new Turn();
            u.at = t.optDouble("at"); u.kind = t.optString("kind"); u.road = t.optString("road");
            turns.add(u);
        }
        times = pairs(route.optJSONArray("times"));
        to = route.isNull("to") ? "" : route.optString("to");
        demo = route.optBoolean("demo");
        lost = say(route.optJSONObject("lost"));
        if (pace != null && pace.length() == 2) setPace(pace.optDouble(0), pace.optDouble(1));
    }

    private static Say say(JSONObject p) { return p == null || p.isNull("text") || p.isNull("lang") ? null : new Say(p.optString("text"), p.optString("lang")); }

    // metres east and north of point i: over such distances the ground is flat
    private double x(int i, double lon2) { return (lon2 - lon[i]) * 111_195 * Math.cos(Math.toRadians(lat[i])); }
    private double y(int i, double lat2) { return (lat2 - lat[i]) * 111_195; }
    private static double clamp(double v, double a, double b) { return Math.min(b, Math.max(a, v)); }

    /** The next position; returns what should be said now, if anything. */
    Say move(Location fix) {
        if (!fix.hasAccuracy() || fix.getAccuracy() >= 60) return null;
        Say say = move(fix.getLatitude(), fix.getLongitude());
        long now = fix.getElapsedRealtimeNanos();
        if (last != 0 && fix.hasSpeed()) feed(fix.getSpeed(), (now - last) / 1e9);
        last = now;
        return say;
    }

    private Say move(double la, double lo) {
        double best = Double.POSITIVE_INFINITY, at = 0;
        int hit = segment;
        for (int i = Math.max(0, segment - 3); i < Math.min(lat.length - 1, segment + 150); i++) {
            double wx = x(i, lon[i + 1]), wy = y(i, lat[i + 1]), px = x(i, lo), py = y(i, la), l2 = wx * wx + wy * wy;
            double f = l2 > 0 ? clamp((px * wx + py * wy) / l2, 0, 1) : 0, d = Math.hypot(px - f * wx, py - f * wy);
            if (d < best) { best = d; at = along[i] + f * (along[i + 1] - along[i]); hit = i; }
        }
        astray = best > 45 ? astray + 1 : 0;
        if (best > 45) return astray == 5 ? lost : null;
        segment = hit;
        return reach(at);
    }

    /** A demo drive behind another app: three times as fast as a real one, like on the screen. */
    Say pretend(double seconds) {
        double now = time(metres) + 3 * seconds;
        for (int i = 1; i < times.length; i++) if (times[i][1] >= now) {
            double[] a = times[i - 1], b = times[i];
            return reach(a[0] + (b[0] - a[0]) * clamp((now - a[1]) / Math.max(.1, b[1] - a[1]), 0, 1));
        }
        return reach(along[along.length - 1]);
    }

    /** This many metres from the start; returns what should be said now, if anything. */
    Say reach(double at) {
        metres = at;
        Prompt due = null;
        for (Prompt p : prompts) if (p.from <= at && at < p.to && !done.contains(p.key)) due = p;
        if (due == null) return null;
        for (Prompt p : prompts) if (p.from <= at) done.add(p.key);
        return due.say;
    }

    private static double[][] pairs(JSONArray a) {
        List<double[]> out = new ArrayList<>();
        for (int i = 0; a != null && i < a.length(); i++) {
            JSONArray p = a.optJSONArray(i);
            if (p != null && p.length() == 2) out.add(new double[] {p.optDouble(0), p.optDouble(1)});
        }
        return out.toArray(new double[0][]);
    }

    /** New live traffic for the rest of the road: it knows the jams, so your pace starts afresh. */
    void setTimes(JSONArray t) {
        double[][] n = pairs(t);
        if (n.length == 0) return;
        times = n;
        near = far = 1;
        kept = 0;
    }

    void setPace(double near, double far) {
        this.near = near; this.far = far;
        moved = moved || near != 1 || far != 1;
    }

    private static double step(double was, double r, double seconds, double tau) { return was + (r - was) * (1 - Math.exp(-Math.min(seconds, 5) / tau)); }

    private void feed(double speed, double seconds) {
        double end = along[along.length - 1], a = Math.max(0, Math.min(metres, end) - 150), b = Math.min(end, metres + 150);
        double expected = Math.min(45, (b - a) / Math.max(1, time(b) - time(a))), r = Math.min(2.5, speed / Math.max(1, expected));
        if (speed > Math.min(2, expected / 2)) moved = true;
        if (!moved || seconds <= 0) return;            // not on the way yet
        still = speed < Math.min(1.5, expected / 4) ? still + Math.min(seconds, 5) : 0;
        near = clamp(step(near, r, seconds, still > 90 ? 60 : still > 0 ? 300 : 45), .35, 1.8);
        far = clamp(step(far, r, seconds, still > 0 ? Math.max(600, total() - time(metres)) : 600), .5, 1.6);
    }

    private double total() { return times.length == 0 ? 0 : times[times.length - 1][1]; }

    /** Seconds to the end; the arrival time stays put until it is 20 s out (a minute on a trip of hours), as in Nav.remaining() in web/app.js. */
    private double left() {
        double now = System.currentTimeMillis() / 1000.0, here = time(metres), soon = time(metres + 4000);
        double raw = Math.max(0, soon - here) / near + Math.max(0, total() - soon) / far;
        if (demo) return raw;
        if (Math.abs(now + raw - kept) > Math.min(Math.max(20, raw / 200), raw / 6)) kept = now + raw;
        return Math.max(0, kept - now);
    }

    private double time(double m) {
        for (int i = 1; i < times.length; i++) if (m <= times[i][0]) {
            double[] a = times[i - 1], b = times[i];
            return a[1] + (b[1] - a[1]) * clamp((m - a[0]) / Math.max(1, b[0] - a[0]), 0, 1);
        }
        return total();
    }

    /** What the notification and the small window show. */
    Ride ride() {
        double end = along[along.length - 1], left = left();
        int i = 0;
        while (i < turns.size() && turns.get(i).at <= metres) i++;
        boolean more = i < turns.size();
        double at = more ? turns.get(i).at : end, ahead = Math.max(0, at - metres);
        Ride r = new Ride();
        r.kind = more ? turns.get(i).kind : "arrive";
        r.road = more ? turns.get(i).road : "Destination";
        int step = ahead < 1000 ? 10 : ahead < 10_000 ? 100 : 1000;
        r.metres = Math.max(10, (int) Math.round(ahead / step) * step);
        if (i + 1 < turns.size() && turns.get(i + 1).at - at < 600) r.next = turns.get(i + 1).kind;
        r.minutes = Math.max(1, (int) Math.round(left / 60));
        r.arrival = Math.round((System.currentTimeMillis() / 1000.0 + left) / 60) * 60_000L;
        r.km = Math.max(0, Math.round((end - metres) / 100) / 10.0);
        r.done = end > 0 ? Math.min(1, Math.round(metres / end * 100) / 100.0) : 0;
        r.lost = astray >= 5;
        r.arrived = end - metres < 25;
        r.to = to;
        return r;
    }
}
