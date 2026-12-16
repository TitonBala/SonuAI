package ai.sonu.companion;

import androidx.annotation.NonNull;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.URL;
import java.net.URLEncoder;
import java.net.UnknownHostException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

import okhttp3.Dns;

/**
 * SonuDnsResolver v2.5.2 — Carrier-Proof DNS Resolver for South Asian / Mobile Data Networks.
 * Uses Android System DNS first, and automatically falls back to direct-IP DNS-over-HTTPS (DoH)
 * via Cloudflare (1.1.1.1) and Google (8.8.8.8) whenever ISP DNS fails on *.trycloudflare.com,
 * *.lhr.life, or ntfy.sh!
 */
public final class SonuDnsResolver implements Dns {
    public static final SonuDnsResolver INSTANCE = new SonuDnsResolver();

    private static final String[] DOH_ENDPOINTS = new String[]{
            "https://1.1.1.1/dns-query?name=",
            "https://1.0.0.1/dns-query?name=",
            "https://8.8.8.8/resolve?name="
    };

    private static final class CacheEntry {
        final List<InetAddress> addresses;
        final long expiresAtMs;

        CacheEntry(List<InetAddress> addresses, long expiresAtMs) {
            this.addresses = addresses;
            this.expiresAtMs = expiresAtMs;
        }
    }

    private final Map<String, CacheEntry> cache = new ConcurrentHashMap<>();

    private SonuDnsResolver() {}

    @NonNull
    @Override
    public List<InetAddress> lookup(@NonNull String hostname) throws UnknownHostException {
        String host = hostname.trim();
        if (host.isEmpty()) {
            throw new UnknownHostException("Empty hostname");
        }
        // 1. Try fast OS resolver first
        try {
            List<InetAddress> sys = Dns.SYSTEM.lookup(host);
            if (!sys.isEmpty()) {
                cache.put(host, new CacheEntry(sys, System.currentTimeMillis() + 120_000L));
                return sys;
            }
        } catch (UnknownHostException ignored) {
            // Fall through to cached or DoH resolution!
        }

        // 2. Check recent cache
        CacheEntry hit = cache.get(host);
        if (hit != null && System.currentTimeMillis() < hit.expiresAtMs && !hit.addresses.isEmpty()) {
            return hit.addresses;
        }

        // 3. Direct-IP DNS-over-HTTPS (1.1.1.1 / 1.0.0.1 / 8.8.8.8 — bypasses broken carrier DNS!)
        List<InetAddress> doh = resolveViaDoh(host);
        if (!doh.isEmpty()) {
            cache.put(host, new CacheEntry(doh, System.currentTimeMillis() + 180_000L));
            return doh;
        }

        if (hit != null && !hit.addresses.isEmpty()) {
            return hit.addresses;
        }
        throw new UnknownHostException("Unable to resolve host via System DNS or DoH: " + host);
    }

    private static List<InetAddress> resolveViaDoh(String host) {
        List<InetAddress> out = new ArrayList<>();
        for (String prefix : DOH_ENDPOINTS) {
            HttpURLConnection conn = null;
            try {
                String qUrl = prefix + URLEncoder.encode(host, "UTF-8") + "&type=A";
                conn = (HttpURLConnection) new URL(qUrl).openConnection();
                conn.setRequestMethod("GET");
                conn.setConnectTimeout(2600);
                conn.setReadTimeout(2600);
                conn.setRequestProperty("Accept", "application/dns-json");
                if (conn.getResponseCode() == 200) {
                    StringBuilder sb = new StringBuilder();
                    try (BufferedReader br = new BufferedReader(
                            new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8))) {
                        String ln;
                        while ((ln = br.readLine()) != null) sb.append(ln);
                    }
                    JSONObject json = new JSONObject(sb.toString());
                    JSONArray answers = json.optJSONArray("Answer");
                    if (answers != null) {
                        for (int i = 0; i < answers.length(); i++) {
                            JSONObject ans = answers.optJSONObject(i);
                            if (ans != null && ans.optInt("type", 0) == 1) {
                                String ip = ans.optString("data", "").trim();
                                if (!ip.isEmpty()) {
                                    out.add(InetAddress.getByName(ip));
                                }
                            }
                        }
                    }
                    if (!out.isEmpty()) {
                        return out;
                    }
                }
            } catch (Exception ignored) {
            } finally {
                if (conn != null) conn.disconnect();
            }
        }
        return out;
    }
}
