package app.rasta.islamabad;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;

/** One reminder at a time; without a text the current one is taken back. It survives a restart of the phone. */
public final class Reminder extends BroadcastReceiver {
    static void set(Context c, long at, String text) {
        SharedPreferences.Editor kept = c.getSharedPreferences("reminder", Context.MODE_PRIVATE).edit();
        AlarmManager alarm = c.getSystemService(AlarmManager.class);
        PendingIntent ring = PendingIntent.getBroadcast(c, 0, new Intent(c, Reminder.class), PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        alarm.cancel(ring);
        if (text == null) { kept.clear().apply(); return; }
        kept.putLong("at", at).putString("text", text).apply();
        at = Math.max(at, System.currentTimeMillis() + 1000);
        if (Build.VERSION.SDK_INT < 31 || alarm.canScheduleExactAlarms()) alarm.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, ring);
        else alarm.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, ring);
    }

    @Override public void onReceive(Context c, Intent why) {
        SharedPreferences kept = c.getSharedPreferences("reminder", Context.MODE_PRIVATE);
        String text = kept.getString("text", null);
        if (text == null) return;
        if (Intent.ACTION_BOOT_COMPLETED.equals(why.getAction())) { set(c, kept.getLong("at", 0), text); return; }
        kept.edit().clear().apply();
        NotificationManager notes = c.getSystemService(NotificationManager.class);
        notes.createNotificationChannel(new NotificationChannel("reminder", "Reminders", NotificationManager.IMPORTANCE_HIGH));
        PendingIntent open = PendingIntent.getActivity(c, 0, new Intent(c, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
        notes.notify(2, new Notification.Builder(c, "reminder").setSmallIcon(R.drawable.arrow).setContentTitle("Rasta").setContentText(text).setContentIntent(open).setAutoCancel(true).build());
    }
}
