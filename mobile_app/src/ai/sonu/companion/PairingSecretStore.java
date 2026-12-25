package ai.sonu.companion;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;

import java.security.GeneralSecurityException;
import java.security.KeyStore;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/**
 * Android Keystore-backed storage for SonuLink pairing credentials.
 * Legacy plaintext values are removed before migration. If encryption,
 * decryption or cleanup fails, the credential is not returned to callers.
 */
public final class PairingSecretStore {
    private static final String SECRET_PREFS = "sonu_pairing_secrets";
    private static final String LEGACY_PREFS = "sonu_prefs";
    private static final String KEY_ALIAS = "sonu_pairing_secrets_aes_gcm_v1";
    private static final String FORMAT = "v1:";
    private static final String[] SECRET_KEYS = new String[] {
            "pair_token", "pair_id", "secret_key_hex",
            "bound_pair_token", "bound_pair_id"
    };

    private PairingSecretStore() {}

    private static SharedPreferences securePrefs(Context context) {
        return context.getApplicationContext().getSharedPreferences(SECRET_PREFS, Context.MODE_PRIVATE);
    }

    private static SharedPreferences legacyPrefs(Context context) {
        return context.getApplicationContext().getSharedPreferences(LEGACY_PREFS, Context.MODE_PRIVATE);
    }

    private static SecretKey getOrCreateKey() throws GeneralSecurityException {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        try {
            store.load(null);
            java.security.Key existing = store.getKey(KEY_ALIAS, null);
            if (existing instanceof SecretKey) return (SecretKey) existing;
        } catch (Exception e) {
            throw new GeneralSecurityException("Unable to read Android Keystore key", e);
        }

        KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        KeyGenParameterSpec spec = new KeyGenParameterSpec.Builder(
                KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .setRandomizedEncryptionRequired(true)
                .build();
        generator.init(spec);
        return generator.generateKey();
    }

    private static String encrypt(String plaintext) throws GeneralSecurityException {
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey());
        byte[] iv = cipher.getIV();
        byte[] ciphertext = cipher.doFinal(plaintext.getBytes(java.nio.charset.StandardCharsets.UTF_8));
        return FORMAT + Base64.encodeToString(iv, Base64.NO_WRAP)
                + ":" + Base64.encodeToString(ciphertext, Base64.NO_WRAP);
    }

    private static String decrypt(String envelope) throws GeneralSecurityException {
        if (envelope == null || !envelope.startsWith(FORMAT)) {
            throw new GeneralSecurityException("Unsupported pairing-secret format");
        }
        String[] parts = envelope.substring(FORMAT.length()).split(":", 2);
        if (parts.length != 2) throw new GeneralSecurityException("Malformed pairing-secret envelope");
        byte[] iv = Base64.decode(parts[0], Base64.NO_WRAP);
        byte[] ciphertext = Base64.decode(parts[1], Base64.NO_WRAP);
        if (iv.length != 12 || ciphertext.length < 16) {
            throw new GeneralSecurityException("Invalid AES-GCM envelope");
        }
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE, getOrCreateKey(), new GCMParameterSpec(128, iv));
        byte[] plaintext = cipher.doFinal(ciphertext);
        return new String(plaintext, java.nio.charset.StandardCharsets.UTF_8);
    }

    private static boolean removeSecureSecret(Context context, String key) {
        try {
            SharedPreferences secure = securePrefs(context);
            return secure.edit().remove(key).commit() && !secure.contains(key);
        } catch (Exception e) {
            return false;
        }
    }

    private static boolean removeLegacySecret(Context context, String key) {
        try {
            SharedPreferences legacy = legacyPrefs(context);
            if (!legacy.contains(key)) return true;
            return legacy.edit().remove(key).commit() && !legacy.contains(key);
        } catch (Exception e) {
            return false;
        }
    }

    /** Reads a secret, migrating legacy plaintext only after removing its old copy. */
    public static synchronized String get(Context context, String key) {
        if (context == null || !isSecretKey(key)) return "";
        SharedPreferences secure;
        String envelope;
        try {
            secure = securePrefs(context);
            envelope = secure.getString(key, null);
        } catch (Exception e) {
            if (!removeSecureSecret(context, key)) return "";
            secure = securePrefs(context);
            envelope = null;
        }

        if (envelope != null) {
            // Do not use an encrypted copy while an old plaintext copy remains.
            if (!removeLegacySecret(context, key)) return "";
            try {
                return decrypt(envelope);
            } catch (Exception e) {
                removeSecureSecret(context, key);
                removeLegacySecret(context, key);
                return "";
            }
        }

        String plaintext;
        try {
            plaintext = legacyPrefs(context).getString(key, "");
        } catch (Exception e) {
            removeLegacySecret(context, key);
            return "";
        }
        if (plaintext == null || plaintext.isEmpty()) {
            removeLegacySecret(context, key);
            return "";
        }

        // Erase first so a failed/crashed migration cannot leave active plaintext.
        if (!removeLegacySecret(context, key)) return "";
        if (!put(context, key, plaintext)) return "";
        return plaintext;
    }

    /** Stores one secret encrypted with an Android Keystore AES-GCM key. */
    public static synchronized boolean put(Context context, String key, String value) {
        if (context == null || !isSecretKey(key)) return false;
        if (value == null || value.isEmpty()) {
            boolean secureRemoved = removeSecureSecret(context, key);
            boolean legacyRemoved = removeLegacySecret(context, key);
            return secureRemoved && legacyRemoved;
        }
        if (!removeLegacySecret(context, key)) return false;
        try {
            String envelope = encrypt(value);
            SharedPreferences secure = securePrefs(context);
            if (!secure.edit().putString(key, envelope).commit()) {
                removeSecureSecret(context, key);
                return false;
            }
            if (!envelope.equals(secure.getString(key, null))) {
                removeSecureSecret(context, key);
                return false;
            }
            return true;
        } catch (Exception e) {
            removeSecureSecret(context, key);
            return false;
        }
    }

    public static synchronized void remove(Context context, String key) {
        if (context == null || !isSecretKey(key)) return;
        removeSecureSecret(context, key);
        removeLegacySecret(context, key);
    }

    /** Migrate all old credential keys and remove the legacy QR URL. */
    public static synchronized boolean migrateLegacyCredentials(Context context) {
        if (context == null) return false;
        boolean clean = true;
        SharedPreferences legacy;
        SharedPreferences secure;
        try {
            legacy = legacyPrefs(context);
            secure = securePrefs(context);
        } catch (Exception e) {
            return false;
        }
        for (String key : SECRET_KEYS) {
            try {
                boolean hadLegacyValue = legacy.contains(key) && legacy.getString(key, "").length() > 0;
                String migrated = get(context, key);
                if (hadLegacyValue && (migrated.isEmpty() || !secure.contains(key))) clean = false;
            } catch (Exception e) {
                clean = false;
            }
            clean = removeLegacySecret(context, key) && clean;
        }
        return clearLegacyPairingUrl(context) && clean;
    }

    /** Remove all current and legacy pairing secrets and the QR URL that held them. */
    public static synchronized boolean clear(Context context) {
        if (context == null) return false;
        try {
            SharedPreferences secure = securePrefs(context);
            SharedPreferences legacy = legacyPrefs(context);
            SharedPreferences.Editor secureEdit = secure.edit();
            SharedPreferences.Editor legacyEdit = legacy.edit().remove("last_pair_raw");
            for (String key : SECRET_KEYS) {
                secureEdit.remove(key);
                legacyEdit.remove(key);
            }
            boolean secureCommitted = secureEdit.commit();
            boolean legacyCommitted = legacyEdit.commit();
            if (!secureCommitted || !legacyCommitted) return false;
            if (legacy.contains("last_pair_raw")) return false;
            for (String key : SECRET_KEYS) {
                if (secure.contains(key) || legacy.contains(key)) return false;
            }
            return true;
        } catch (Exception e) {
            return false;
        }
    }

    /** Drop the old persisted QR, which included the token and secret in its query. */
    public static synchronized boolean clearLegacyPairingUrl(Context context) {
        if (context == null) return false;
        try {
            SharedPreferences legacy = legacyPrefs(context);
            if (!legacy.contains("last_pair_raw")) return true;
            return legacy.edit().remove("last_pair_raw").commit() && !legacy.contains("last_pair_raw");
        } catch (Exception e) {
            return false;
        }
    }

    private static boolean isSecretKey(String key) {
        if (key == null) return false;
        for (String allowed : SECRET_KEYS) {
            if (allowed.equals(key)) return true;
        }
        return false;
    }
}
