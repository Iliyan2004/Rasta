package app.rasta.islamabad;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.text.TextPaint;
import android.text.TextUtils;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;

/** What the notification and the small window over other apps show of a drive, and how it is drawn. The same as App/Ride.swift. */
final class Ride {
    String kind = "straight", road = "", next, to = "";     // next: the turn right after this one
    int metres, minutes;                                    // to that turn, rounded as it is shown; to the end
    long arrival;
    double km, done;
    boolean lost, arrived;

    static final int WIDE = 340, HIGH = 158, INK = 0xFF101936;
    private static final int COBALT = 0xFF7D97FF, GREEN = 0xFF3DDC97;

    @Override public boolean equals(Object o) {
        if (!(o instanceof Ride)) return false;
        Ride r = (Ride) o;
        return kind.equals(r.kind) && road.equals(r.road) && Objects.equals(next, r.next) && to.equals(r.to) && metres == r.metres && minutes == r.minutes
            && arrival == r.arrival && km == r.km && done == r.done && lost == r.lost && arrived == r.arrived;
    }
    @Override public int hashCode() { return Objects.hash(kind, road, metres, minutes); }

    boolean sameTurn(Ride r) { return r != null && kind.equals(r.kind) && road.equals(r.road) && lost == r.lost && arrived == r.arrived; }

    /** The same wording as in the app: "3hrs 10mins"; a colon is only for a time of day. */
    String timeLeft() { return (part(minutes / 60, "hr") + " " + part(minutes % 60, "min")).trim(); }
    private static String part(int n, String unit) { return n > 0 ? n + unit + (n > 1 ? "s" : "") : ""; }
    String distance() { return metres < 1000 ? metres + " m" : String.format(Locale.US, metres < 10_000 ? "%.1f km" : "%.0f km", metres / 1000.0); }
    String way() { return String.format(Locale.US, km < 10 ? "%.1f km" : "%.0f km", km); }
    String title() { return arrived ? "Arrived" : lost ? "Off the route" : distance(); }
    String detail() { return arrived ? to : lost ? "Open Rasta for a new one" : road; }
    String clock(Context c) { return android.text.format.DateFormat.getTimeFormat(c).format(new java.util.Date(arrival)); }
    String shape() { return arrived ? "arrive" : lost ? "uturn" : kind; }

    private static TextPaint pen(float size, int weight, int colour) {
        TextPaint p = new TextPaint(Paint.ANTI_ALIAS_FLAG);
        p.setTypeface(weight >= 700 ? Typeface.DEFAULT_BOLD : Typeface.create("sans-serif-medium", Typeface.NORMAL));
        p.setTextSize(size);
        p.setColor(colour);
        p.setFontFeatureSettings("tnum");
        return p;
    }

    /** One line that shrinks to 70 % before it is cut off. */
    private static void line(Canvas c, String s, float x, float base, float room, TextPaint p) {
        float w = p.measureText(s);
        if (w > room) p.setTextSize(p.getTextSize() * Math.max(.7f, room / w));
        c.drawText(TextUtils.ellipsize(s, p, room, TextUtils.TruncateAt.END).toString(), x, base, p);
    }

    /** The turn, and under it the rest of the way, on a card of WIDE by HIGH. */
    void draw(Canvas c, Context context) {
        boolean then = next != null && !lost && !arrived;
        Paint white = new Paint(Paint.ANTI_ALIAS_FLAG);
        white.setColor(0xFFFFFFFF);
        c.drawPath(arrow(shape(), 16, 22, 54), white);
        float room = WIDE - 82 - 16 - (then ? 46 : 0);
        line(c, title(), 82, 51, room, pen(34, 800, 0xFFFFFFFF));
        line(c, detail(), 82, 76, room, pen(18, 600, 0xE6FFFFFF));
        if (then) {
            TextPaint p = pen(13, 600, 0xBFFFFFFF);
            p.setTextAlign(Paint.Align.CENTER);
            c.drawText("Then", WIDE - 32, 38, p);
            white.setColor(0xBFFFFFFF);
            c.drawPath(arrow(next, WIDE - 45, 44, 26), white);
        }
        Paint bar = new Paint(Paint.ANTI_ALIAS_FLAG);
        bar.setColor(0x33FFFFFF);
        c.drawRoundRect(new RectF(16, 98, WIDE - 16, 104), 3, 3, bar);
        bar.setColor(COBALT);
        c.drawRoundRect(new RectF(16, 98, 16 + (float) Math.max(6, (WIDE - 32) * done), 104), 3, 3, bar);
        if (arrived) { c.drawText("Open Rasta to finish", 16, 132, pen(17, 700, 0xFFFFFFFF)); return; }
        c.drawText(timeLeft(), 16, 132, pen(17, 700, GREEN));
        TextPaint p = pen(17, 700, 0xFFFFFFFF);
        p.setTextAlign(Paint.Align.CENTER);
        c.drawText(clock(context), WIDE / 2f, 132, p);
        p.setTextAlign(Paint.Align.RIGHT);
        c.drawText(way(), WIDE - 16, 132, p);
    }

    Bitmap picture(Context context, float scale) {
        Bitmap b = Bitmap.createBitmap((int) (WIDE * scale), (int) (HIGH * scale), Bitmap.Config.ARGB_8888);
        Canvas c = new Canvas(b);
        c.drawColor(INK);
        c.scale(scale, scale);
        draw(c, context);
        return b;
    }

    Bitmap sign(int size) {
        Bitmap b = Bitmap.createBitmap(size, size, Bitmap.Config.ARGB_8888);
        Canvas c = new Canvas(b);
        Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        p.setColor(INK);
        c.drawRoundRect(new RectF(0, 0, size, size), size * .22f, size * .22f, p);
        p.setColor(0xFFFFFFFF);
        c.drawPath(arrow(shape(), size * .16f, size * .16f, size * .68f), p);
        return b;
    }

    /** The arrows of the app (ICON in web/app.js), arcs written as curves. */
    static Path arrow(String kind, float x, float y, float size) {
        String[] w = SHAPES.getOrDefault(kind, SHAPES.get("straight")).split(" ");
        float k = size / 24;
        Path p = new Path();
        for (int i = 0; i < w.length; ) switch (w[i++]) {
            case "M": p.moveTo(x + f(w[i++]) * k, y + f(w[i++]) * k); break;
            case "L": p.lineTo(x + f(w[i++]) * k, y + f(w[i++]) * k); break;
            case "C": p.cubicTo(x + f(w[i++]) * k, y + f(w[i++]) * k, x + f(w[i++]) * k, y + f(w[i++]) * k, x + f(w[i++]) * k, y + f(w[i++]) * k); break;
            default: p.close();
        }
        return p;
    }
    private static float f(String s) { return Float.parseFloat(s); }

    private static final Map<String, String> SHAPES = new HashMap<>();
    static {
        SHAPES.put("straight", "M 12 2 L 18 8 L 14 8 L 14 22 L 10 22 L 10 8 L 6 8 Z");
        SHAPES.put("flyover", "M 12 2 L 17 7 L 13.5 7 L 13.5 12 L 10.5 12 L 10.5 7 L 7 7 Z M 2 19 C 5 13.5 19 13.5 22 19 L 22 21.5 C 19 16.5 5 16.5 2 21.5 Z");
        SHAPES.put("underpass", "M 2 4.5 C 5 9.5 19 9.5 22 4.5 L 22 7 C 19 12.5 5 12.5 2 7 Z M 12 22 L 7 17 L 10.5 17 L 10.5 12 L 13.5 12 L 13.5 17 L 17 17 Z");
        SHAPES.put("right", "M 4 22 L 4 12 C 4 11.3 4.18 10.61 4.54 10 C 4.89 9.39 5.39 8.89 6 8.54 C 6.61 8.18 7.3 8 8 8 L 16 8 L 16 4 L 22 10 L 16 16 L 16 12 L 8 12 L 8 22 Z");
        SHAPES.put("left", "M 20 22 L 20 12 C 20 11.3 19.82 10.61 19.46 10 C 19.11 9.39 18.61 8.89 18 8.54 C 17.39 8.18 16.7 8 16 8 L 8 8 L 8 4 L 2 10 L 8 16 L 8 12 L 16 12 L 16 22 Z");
        SHAPES.put("uturn", "M 8 22 L 8 9 C 8 8.12 8.23 7.26 8.67 6.5 C 9.11 5.74 9.74 5.11 10.5 4.67 C 11.26 4.23 12.12 4 13 4 C 13.88 4 14.74 4.23 15.5 4.67 C 16.26 5.11 16.89 5.74 17.33 6.5 C 17.77 7.26 18 8.12 18 9 L 18 14 L 21 14 L 16 20 L 11 14 L 14 14 L 14 9 C 14 8.82 13.95 8.65 13.87 8.5 C 13.78 8.35 13.65 8.22 13.5 8.13 C 13.35 8.05 13.18 8 13 8 C 12.82 8 12.65 8.05 12.5 8.13 C 12.35 8.22 12.22 8.35 12.13 8.5 C 12.05 8.65 12 8.82 12 9 L 12 22 Z");
        SHAPES.put("slight_right", "M 7 22 L 7 13.5 L 13.2 7.3 L 9 7.3 L 9 3 L 20 3 L 20 14 L 16 14 L 16 10 L 11 15 L 11 22 Z");
        SHAPES.put("slight_left", "M 17 22 L 17 13.5 L 10.8 7.3 L 15 7.3 L 15 3 L 4 3 L 4 14 L 8 14 L 8 10 L 13 15 L 13 22 Z");
        SHAPES.put("roundabout", "M 10 22 L 10 17.7 C 9 17.36 8.11 16.77 7.42 15.98 C 6.73 15.19 6.25 14.23 6.04 13.2 C 5.84 12.17 5.9 11.1 6.24 10.11 C 6.57 9.11 7.16 8.22 7.95 7.52 C 8.74 6.83 9.69 6.35 10.72 6.14 C 11.75 5.93 12.82 5.99 13.82 6.32 C 14.82 6.66 15.71 7.24 16.41 8.03 C 17.11 8.82 17.59 9.77 17.8 10.8 L 20.8 10 L 17 15.5 L 11.7 11.8 L 14.6 11.4 C 14.51 10.89 14.29 10.41 13.96 10.01 C 13.62 9.61 13.19 9.3 12.71 9.11 C 12.22 8.93 11.69 8.88 11.18 8.96 C 10.67 9.04 10.18 9.25 9.78 9.58 C 9.37 9.9 9.05 10.32 8.86 10.81 C 8.67 11.29 8.6 11.82 8.67 12.33 C 8.74 12.85 8.95 13.33 9.27 13.75 C 9.58 14.16 10 14.48 10.48 14.69 C 10.96 14.89 11.48 14.96 12 14.9 L 14 15.2 L 14 22 Z");
        SHAPES.put("arrive", "M 12 2 C 10.77 2 9.56 2.32 8.5 2.94 C 7.44 3.55 6.55 4.44 5.94 5.5 C 5.32 6.56 5 7.77 5 9 C 5 14 12 22 12 22 C 12 22 19 14 19 9 C 19 7.77 18.68 6.56 18.06 5.5 C 17.45 4.44 16.56 3.55 15.5 2.94 C 14.44 2.32 13.23 2 12 2 Z M 12 11.5 C 11.56 11.5 11.13 11.38 10.75 11.17 C 10.37 10.95 10.05 10.63 9.83 10.25 C 9.62 9.87 9.5 9.44 9.5 9 C 9.5 8.56 9.62 8.13 9.83 7.75 C 10.05 7.37 10.37 7.05 10.75 6.83 C 11.13 6.62 11.56 6.5 12 6.5 C 12.44 6.5 12.87 6.62 13.25 6.83 C 13.63 7.05 13.95 7.37 14.17 7.75 C 14.38 8.13 14.5 8.56 14.5 9 C 14.5 9.44 14.38 9.87 14.17 10.25 C 13.95 10.63 13.63 10.95 13.25 11.17 C 12.87 11.38 12.44 11.5 12 11.5 Z");
    }
}
