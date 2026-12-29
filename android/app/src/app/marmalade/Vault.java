// SPDX-License-Identifier: AGPL-3.0-or-later
package app.marmalade;

import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import java.security.KeyStore;
import java.util.Arrays;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** Locks and unlocks Marmalade's secrets with a key that Android keeps and never gives out. */
public final class Vault {
    private static final String NAME = "marmalade";
    private static final int START = 12; // bytes of the random start that comes before what was locked

    private static synchronized SecretKey key(boolean make) throws Exception {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        SecretKey key = (SecretKey) store.getKey(NAME, null);
        if (key != null || !make)
            return key;
        KeyGenerator maker = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        maker.init(new KeyGenParameterSpec.Builder(NAME, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            .build());
        return maker.generateKey();
    }

    /** Null when it can't be done. */
    public static byte[] lock(byte[] plain) {
        try {
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.ENCRYPT_MODE, key(true));
            byte[] locked = cipher.doFinal(plain);
            byte[] all = Arrays.copyOf(cipher.getIV(), START + locked.length);
            System.arraycopy(locked, 0, all, START, locked.length);
            return all;
        } catch (Exception problem) {
            return null;
        }
    }

    public static byte[] unlock(byte[] all) {
        try {
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.DECRYPT_MODE, key(false), new GCMParameterSpec(128, all, 0, START));
            return cipher.doFinal(all, START, all.length - START);
        } catch (Exception problem) {
            return null;
        }
    }
}
