// SPDX-License-Identifier: AGPL-3.0-or-later
package app.marmalade;

import android.app.Activity;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobScheduler;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;
import android.provider.Settings;

/** Notifications, and the look at the budgets that brings them (Check). */
public final class Alerts {
    private static final String NAME = "budgets", ASK = "android.permission.POST_NOTIFICATIONS";
    private static final long EVERY = 6 * 60 * 60 * 1000; // the bank is still only asked once a day

    private static SharedPreferences kept(Context context) {
        return context.getSharedPreferences("alerts", Context.MODE_PRIVATE);
    }

    private static NotificationManager manager(Context context) {
        return context.getSystemService(NotificationManager.class);
    }

    /** Whether they are wanted and the phone lets them through. */
    static boolean on(Context context) {
        return kept(context).getBoolean("on", false) && manager(context).areNotificationsEnabled();
    }

    static void set(Context context, boolean on) {
        kept(context).edit().putBoolean("on", on).apply();
        schedule(context);
        if (!on || manager(context).areNotificationsEnabled())
            return;
        Activity activity = (Activity) context;
        boolean first = !kept(context).getBoolean("asked", false);
        if (Build.VERSION.SDK_INT >= 33 && (first || activity.shouldShowRequestPermissionRationale(ASK))) {
            kept(context).edit().putBoolean("asked", true).apply();
            activity.requestPermissions(new String[] {ASK}, 1);
        } else { // they were turned down for good, so only the phone's settings can bring them back
            activity.startActivity(new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                .putExtra(Settings.EXTRA_APP_PACKAGE, context.getPackageName()));
        }
    }

    /** Also at every start, as closing an app by force makes Android forget it. */
    static void schedule(Context context) {
        JobScheduler jobs = context.getSystemService(JobScheduler.class);
        if (!kept(context).getBoolean("on", false))
            jobs.cancel(1);
        else if (jobs.getPendingJob(1) == null)
            jobs.schedule(new JobInfo.Builder(1, new ComponentName(context, Check.class))
                .setPeriodic(EVERY)
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPersisted(true)
                .build());
    }

    static void show(Context context, String title, String text) {
        NotificationManager manager = manager(context);
        manager.createNotificationChannel(
            new NotificationChannel(NAME, "Budgets", NotificationManager.IMPORTANCE_DEFAULT));
        Intent open = context.getPackageManager().getLaunchIntentForPackage(context.getPackageName());
        manager.notify(title, 1, new Notification.Builder(context, NAME)
            .setSmallIcon(R.drawable.notice)
            .setColor(0xffe5610b)
            .setContentTitle(title)
            .setContentText(text)
            .setContentIntent(PendingIntent.getActivity(context, 0, open, PendingIntent.FLAG_IMMUTABLE))
            .setAutoCancel(true)
            .build());
    }
}
