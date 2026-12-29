// SPDX-License-Identifier: AGPL-3.0-or-later
package app.marmalade;

import android.content.ActivityNotFoundException;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.MediaStore;
import java.io.File;
import java.io.FileInputStream;
import java.io.InputStream;
import java.io.OutputStream;

/** Puts what Marmalade makes in Downloads, and opens it. */
public final class Files {
    /** Gives back where it is, or nothing if it couldn't be saved. */
    static String save(Context context, String path, String type) {
        File file = new File(path);
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q)
            return "";
        ContentResolver resolver = context.getContentResolver();
        ContentValues about = new ContentValues();
        about.put(MediaStore.MediaColumns.DISPLAY_NAME, file.getName());
        about.put(MediaStore.MediaColumns.MIME_TYPE, type);
        about.put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS);
        Uri place = null;
        try {
            place = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, about);
            try (InputStream in = new FileInputStream(file); OutputStream out = resolver.openOutputStream(place)) {
                byte[] piece = new byte[65536];
                for (int size; (size = in.read(piece)) > 0;)
                    out.write(piece, 0, size);
            }
            return place.toString();
        } catch (Exception error) {
            if (place != null)
                resolver.delete(place, null, null);
            return "";
        }
    }

    static boolean open(Context context, String place, String type) {
        Uri uri = Uri.parse(place);
        Intent view = new Intent(Intent.ACTION_VIEW).setDataAndType(uri, type);
        Intent send = new Intent(Intent.ACTION_SEND).setType(type).putExtra(Intent.EXTRA_STREAM, uri);
        for (Intent intent : new Intent[] {view, Intent.createChooser(send, null)}) {
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
            try {
                context.startActivity(intent);
                return true;
            } catch (ActivityNotFoundException nothingOpensIt) {
                // then it can still be sent somewhere
            }
        }
        return false;
    }
}
