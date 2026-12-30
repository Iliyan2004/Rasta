package app.rasta.islamabad;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;
import android.util.Log;
import android.widget.RemoteViews;

/** Keeps location running behind other apps during a drive, and shows the drive on the lock screen: the card of the iPhone app. */
public final class DriveService extends Service {
    static Ride ride;
    static boolean up;                     // on the screen; before that it must not be stopped, Android insists
    private static boolean coming;

    private static Notification card(Context c) {
        c.getSystemService(NotificationManager.class).createNotificationChannel(new NotificationChannel("drive", "Driving", NotificationManager.IMPORTANCE_LOW));
        PendingIntent open = PendingIntent.getActivity(c, 0, new Intent(c, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
        RemoteViews big = new RemoteViews(c.getPackageName(), R.layout.card);
        big.setImageViewBitmap(R.id.card, ride.picture(c, 2));
        Notification.Builder b = new Notification.Builder(c, "drive").setSmallIcon(R.drawable.arrow).setLargeIcon(ride.sign(128))
            .setContentTitle(ride.arrived ? ride.title() : ride.title() + " · " + ride.detail())
            .setContentText(ride.arrived ? ride.to : ride.timeLeft() + " · " + ride.clock(c) + " · " + ride.way())
            .setCustomBigContentView(big).setColor(Ride.INK).setContentIntent(open).setOngoing(true).setOnlyAlertOnce(true).setShowWhen(false)
            .setCategory(Notification.CATEGORY_NAVIGATION).setVisibility(Notification.VISIBILITY_PUBLIC);
        if (Build.VERSION.SDK_INT >= 31) b.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE);
        return b.build();
    }

    static void start(Context c, Ride r) {
        ride = r;
        if (up || coming) { if (up) show(c, r); return; }
        try { coming = true; c.startForegroundService(new Intent(c, DriveService.class)); } catch (Exception e) { coming = false; Log.w("Rasta", "no card", e); }
    }

    static void show(Context c, Ride r) {
        ride = r;
        c.getSystemService(NotificationManager.class).notify(1, card(c));
    }

    static void stop(Context c) {
        ride = null;
        if (coming) return;                 // onStartCommand sees that there is no drive any more
        c.stopService(new Intent(c, DriveService.class));
        c.getSystemService(NotificationManager.class).cancel(1);
    }

    @Override public int onStartCommand(Intent i, int flags, int id) {
        boolean over = ride == null;
        if (over) ride = new Ride();
        coming = false;
        try {
            if (Build.VERSION.SDK_INT >= 29) startForeground(1, card(this), ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION);
            else startForeground(1, card(this));
            up = true;
            if (over) { ride = null; stopSelf(); }
        } catch (Exception e) { Log.w("Rasta", "no drive in the background", e); stopSelf(); }
        return START_NOT_STICKY;
    }

    @Override public void onDestroy() { up = false; super.onDestroy(); }
    /** When the app is closed for good the card must go with it. */
    @Override public void onTaskRemoved(Intent i) { stopSelf(); }
    @Override public IBinder onBind(Intent i) { return null; }
}
