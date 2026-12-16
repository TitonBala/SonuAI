package ai.sonu.companion;

import android.util.Base64;

import org.json.JSONArray;
import org.json.JSONObject;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.Response;

/**
 * Sonu AI v2.1.1 — Zero-Cost Hybrid Edge Crypto & Encrypted Dead-Drop Discovery.
 * Matches Python `core/mobile/rendezvous.py` byte-for-byte (`SRDV2.` envelope + HMAC-SHA256).
 */
public final class HybridEdgeCrypto {
    private static final SecureRandom RNG = new SecureRandom();

    private HybridEdgeCrypto() {}

    public static byte[] hexToBytes(String hex) {
        if (hex == null) return new byte[0];
        String s = hex.trim();
        if (s.length() % 2 != 0) return new byte[0];
        byte[] out = new byte[s.length() / 2];
        for (int i = 0; i < out.length; i++) {
            int hi = Character.digit(s.charAt(i * 2), 16);
            int lo = Character.digit(s.charAt(i * 2 + 1), 16);
            if (hi < 0 || lo < 0) return new byte[0];
            out[i] = (byte) ((hi << 4) | lo);
        }
        return out;
    }

    public static String bytesToHex(byte[] raw) {
        StringBuilder sb = new StringBuilder(raw.length * 2);
        for (byte b : raw) {
            sb.append(String.format("%02x", b & 0xff));
        }
        return sb.toString();
    }

    public static String deriveTopic(String pairId) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] dig = md.digest(("sonu-hybrid-rdv-v2:" + pairId.trim()).getBytes(StandardCharsets.UTF_8));
            return "sonu_rdv_" + bytesToHex(dig).substring(0, 26);
        } catch (Exception e) {
            return "";
        }
    }

    private static byte[] hmacSha256(byte[] key, byte[] data) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(key, "HmacSHA256"));
        return mac.doFinal(data);
    }

    private static byte[] xorKeystream(byte[] keyBytes, byte[] nonce16, byte[] input) throws Exception {
        byte[] out = new byte[input.length];
        MessageDigest md = MessageDigest.getInstance("SHA-256");
        int offset = 0;
        int counter = 0;
        while (offset < input.length) {
            md.reset();
            md.update(keyBytes);
            md.update(nonce16);
            md.update(ByteBuffer.allocate(4).putInt(counter).array());
            byte[] block = md.digest();
            int n = Math.min(block.length, input.length - offset);
            for (int i = 0; i < n; i++) {
                out[offset + i] = (byte) (input[offset + i] ^ block[i]);
            }
            offset += n;
            counter++;
        }
        return out;
    }

    public static JSONObject decryptDeadDropEnvelope(String envelope, String secretHex) {
        try {
            if (envelope == null || !envelope.startsWith("SRDV2.")) return null;
            byte[] keyBytes = hexToBytes(secretHex);
            if (keyBytes.length < 16) return null;

            String b64 = envelope.substring(6).trim();
            byte[] raw = Base64.decode(b64, Base64.URL_SAFE | Base64.NO_PADDING | Base64.NO_WRAP);
            if (raw.length < 16 + 32 + 2) return null;

            byte[] nonce = new byte[16];
            int ctLen = raw.length - 16 - 32;
            byte[] ct = new byte[ctLen];
            byte[] macGot = new byte[32];
            System.arraycopy(raw, 0, nonce, 0, 16);
            System.arraycopy(raw, 16, ct, 0, ctLen);
            System.arraycopy(raw, 16 + ctLen, macGot, 0, 32);

            byte[] hdr = "SRDV2".getBytes(StandardCharsets.UTF_8);
            byte[] macInput = new byte[hdr.length + 16 + ctLen];
            System.arraycopy(hdr, 0, macInput, 0, hdr.length);
            System.arraycopy(nonce, 0, macInput, hdr.length, 16);
            System.arraycopy(ct, 0, macInput, hdr.length + 16, ctLen);

            byte[] macExp = hmacSha256(keyBytes, macInput);
            if (!MessageDigest.isEqual(macGot, macExp)) return null;

            byte[] pt = xorKeystream(keyBytes, nonce, ct);
            return new JSONObject(new String(pt, StandardCharsets.UTF_8));
        } catch (Exception e) {
            return null;
        }
    }

    private static final String[] RELAY_BASES = new String[]{
        "https://ntfy.sh",
        "https://ntfy.envs.net",
        "https://ntfy.tedomum.net"
    };

    public static String extractWanUrl(JSONObject obj) {
        if (obj == null) return "";
        String w = obj.optString("wan_url", "").trim();
        if (w.isEmpty()) w = obj.optString("public_wss_url", "").trim();
        if (w.isEmpty()) {
            JSONObject edge = obj.optJSONObject("edge");
            if (edge != null) {
                w = edge.optString("wan_url", "").trim();
                if (w.isEmpty()) w = edge.optString("public_wss_url", "").trim();
            }
        }
        return w.endsWith("/") ? w.substring(0, w.length() - 1) : w;
    }

    public static String extractLanUrl(JSONObject obj) {
        if (obj == null) return "";
        String l = obj.optString("lan_url", "").trim();
        if (l.isEmpty()) {
            org.json.JSONArray arr = obj.optJSONArray("lan_urls");
            if (arr != null && arr.length() > 0) {
                l = arr.optString(0, "").trim();
            }
        }
        if (l.isEmpty()) {
            JSONObject edge = obj.optJSONObject("edge");
            if (edge != null) {
                l = edge.optString("lan_url", "").trim();
                if (l.isEmpty()) {
                    org.json.JSONArray arr2 = edge.optJSONArray("lan_urls");
                    if (arr2 != null && arr2.length() > 0) {
                        l = arr2.optString(0, "").trim();
                    }
                }
            }
        }
        return l.endsWith("/") ? l.substring(0, l.length() - 1) : l;
    }

    public static boolean isPrivateLanUrl(String url) {
        if (url == null || url.isEmpty()) return false;
        String low = url.toLowerCase();
        return low.contains("://192.168.")
                || low.contains("://10.")
                || low.contains("://127.")
                || low.matches(".*://172\\.(1[6-9]|2[0-9]|3[0-1])\\..*");
    }

    private static final OkHttpClient RDV_CLIENT = new OkHttpClient.Builder()
            .dns(SonuDnsResolver.INSTANCE)
            .connectTimeout(6500, TimeUnit.MILLISECONDS)
            .readTimeout(8500, TimeUnit.MILLISECONDS)
            .retryOnConnectionFailure(true)
            .build();

    public static List<String> extractAllLanUrls(JSONObject obj) {
        List<String> out = new ArrayList<>();
        if (obj == null) return out;
        String primary = extractLanUrl(obj);
        if (!primary.isEmpty()) out.add(primary);
        JSONArray arr = obj.optJSONArray("lan_urls");
        if (arr != null) {
            for (int i = 0; i < arr.length(); i++) {
                String u = arr.optString(i, "").trim();
                if (u.endsWith("/")) u = u.substring(0, u.length() - 1);
                if (!u.isEmpty() && !out.contains(u)) out.add(u);
            }
        }
        JSONObject edge = obj.optJSONObject("edge");
        if (edge != null) {
            JSONArray arr2 = edge.optJSONArray("lan_urls");
            if (arr2 != null) {
                for (int i = 0; i < arr2.length(); i++) {
                    String u = arr2.optString(i, "").trim();
                    if (u.endsWith("/")) u = u.substring(0, u.length() - 1);
                    if (!u.isEmpty() && !out.contains(u)) out.add(u);
                }
            }
        }
        return out;
    }

    public static JSONObject fetchLatestEndpointsFromDeadDrop(String pairId, String secretHex) {
        if (pairId == null || pairId.isEmpty() || secretHex == null || secretHex.length() < 32) {
            return null;
        }
        String topic = deriveTopic(pairId);
        if (topic.isEmpty()) return null;
        for (String relayBase : RELAY_BASES) {
            Request req = new Request.Builder()
                    .url(relayBase + "/" + topic + "/json?poll=1&since=72h")
                    .header("User-Agent", "SonuAIAgent/" + BuildConfig.SONUAI_VERSION)
                    .get()
                    .build();
            try (Response resp = RDV_CLIENT.newCall(req).execute()) {
                if (!resp.isSuccessful() || resp.body() == null) continue;
                String rawBody = resp.body().string();
                String[] lines = rawBody.split("\\r?\\n");
                JSONObject newest = null;
                long newestTs = -1L;
                for (String rawLine : lines) {
                    String line = rawLine.trim();
                    if (line.isEmpty()) continue;
                    try {
                        JSONObject ev = new JSONObject(line);
                        String msg = ev.optString("message", "");
                        if (msg.startsWith("SRDV2.")) {
                            JSONObject dec = decryptDeadDropEnvelope(msg, secretHex);
                            if (dec != null) {
                                long ts = dec.optLong("ts", 0L);
                                if (ts >= newestTs) {
                                    newestTs = ts;
                                    newest = dec;
                                }
                            }
                        }
                    } catch (Exception ignored) {}
                }
                if (newest != null) return newest;
            } catch (Exception ignored) {
            }
        }
        return null;
    }

    public static String[] signRequest(String secretHex, String cleanPath) {
        try {
            byte[] keyBytes = hexToBytes(secretHex);
            if (keyBytes.length < 16) return null;
            String ts = String.valueOf(System.currentTimeMillis() / 1000L);
            byte[] nb = new byte[6];
            RNG.nextBytes(nb);
            String nonce = bytesToHex(nb);
            String msg = ts + ":" + nonce + ":" + cleanPath;
            String sig = bytesToHex(hmacSha256(keyBytes, msg.getBytes(StandardCharsets.UTF_8)));
            return new String[]{ts, nonce, sig};
        } catch (Exception e) {
            return null;
        }
    }
}
