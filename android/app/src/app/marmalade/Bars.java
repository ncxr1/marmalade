// SPDX-License-Identifier: AGPL-3.0-or-later
package app.marmalade;

import android.app.Activity;
import android.view.View;
import android.view.Window;

/** The strips above and below the app, in its own color. */
public final class Bars {
    static void paint(Activity activity, int color, boolean dark) {
        activity.runOnUiThread(() -> {
            Window window = activity.getWindow();
            window.setStatusBarColor(color);
            window.setNavigationBarColor(color);
            View view = window.getDecorView();
            int light = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
            int now = view.getSystemUiVisibility();
            view.setSystemUiVisibility(dark ? now & ~light : now | light);
            view.setBackgroundColor(color);
        });
    }
}
