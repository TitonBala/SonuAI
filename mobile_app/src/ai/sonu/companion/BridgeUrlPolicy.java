package ai.sonu.companion;

import android.net.Uri;

import java.net.InetAddress;

/** Restricts cleartext SonuLink traffic to literal private/loopback LAN hosts. */
public final class BridgeUrlPolicy {
    private BridgeUrlPolicy() {}

    public static boolean isAllowed(String rawUrl) {
        if (rawUrl == null || rawUrl.trim().isEmpty()) return false;
        try {
            Uri uri = Uri.parse(rawUrl.trim());
            String scheme = uri.getScheme();
            String host = uri.getHost();
            if (scheme == null || host == null || host.isEmpty() || uri.getUserInfo() != null) return false;
            if ("https".equalsIgnoreCase(scheme)) return true;
            if (!"http".equalsIgnoreCase(scheme)) return false;
            return isPrivateLiteralHost(host);
        } catch (Exception e) {
            return false;
        }
    }

    private static boolean isPrivateLiteralHost(String rawHost) {
        String host = rawHost.toLowerCase(java.util.Locale.ROOT);
        if ("localhost".equals(host)) return true;
        if (host.indexOf(':') >= 0) {
            // A colon makes this an IPv6 literal; do not resolve arbitrary DNS names.
            if (!host.matches("[0-9a-f:.%]+")) return false;
            try {
                InetAddress address = InetAddress.getByName(host);
                byte[] bytes = address.getAddress();
                boolean ula = bytes.length == 16 && (bytes[0] & 0xfe) == 0xfc;
                return address.isLoopbackAddress() || address.isLinkLocalAddress()
                        || address.isSiteLocalAddress() || ula;
            } catch (Exception e) {
                return false;
            }
        }
        String[] octets = host.split("\\.", -1);
        if (octets.length != 4) return false;
        int[] ip = new int[4];
        try {
            for (int i = 0; i < 4; i++) {
                if (octets[i].isEmpty() || octets[i].length() > 3) return false;
                ip[i] = Integer.parseInt(octets[i]);
                if (ip[i] < 0 || ip[i] > 255) return false;
            }
        } catch (NumberFormatException e) {
            return false;
        }
        if (ip[0] == 10 || ip[0] == 127 || (ip[0] == 169 && ip[1] == 254)
                || (ip[0] == 192 && ip[1] == 168)) return true;
        return ip[0] == 172 && ip[1] >= 16 && ip[1] <= 31;
    }
}
