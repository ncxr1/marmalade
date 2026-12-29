// SPDX-License-Identifier: AGPL-3.0-or-later
package app.marmalade;

import android.app.job.JobParameters;
import android.app.job.JobServiceEngine;
import android.content.Intent;
import android.os.IBinder;
import android.os.Process;
import org.qtproject.qt.android.bindings.QtService;

/** Android starts this now and then, in a process of its own. It runs Marmalade without a window (--check). */
public final class Check extends QtService {
    private JobServiceEngine jobs;
    private JobParameters job;
    private boolean done;

    @Override
    public void onCreate() {
        jobs = new JobServiceEngine(this) {
            @Override
            public boolean onStartJob(JobParameters given) {
                job = given;
                finish();
                return true;
            }

            @Override
            public boolean onStopJob(JobParameters given) {
                return false; // the next time will do
            }
        };
        super.onCreate();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return jobs.getBinder();
    }

    /** Everything is saved by now, and Qt can hang while it takes itself apart. */
    @Override
    public void onDestroy() {
        Process.killProcess(Process.myPid());
    }

    /** Called when Marmalade has looked. */
    void done() {
        getMainExecutor().execute(() -> {
            done = true;
            finish();
        });
    }

    private void finish() {
        if (done && job != null)
            jobs.jobFinished(job, false);
    }
}
