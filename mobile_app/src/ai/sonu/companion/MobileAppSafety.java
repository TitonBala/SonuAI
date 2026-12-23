package ai.sonu.companion;

import android.app.AppOpsManager;
import android.app.usage.UsageEvents;
import android.app.usage.UsageStatsManager;
import android.content.Context;
import android.content.pm.ApplicationInfo;
import android.os.Process;

import java.text.Normalizer;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Locale;
import java.util.Set;

/** Local policy for excluding mobile-payment apps and guarding foreground UI control. */
final class MobileAppSafety {
    static final String BLOCK_MESSAGE =
            "Mobile-payment and financial apps are excluded from SonuAI Mobile discovery, sync, launch, search, and control.";
    static final String USAGE_ACCESS_REQUIRED =
            "Blocked because SonuAI cannot verify the foreground app for payment-app safety. "
                    + "Enable Usage Access in SONU AI Mobile → Phone Control, then retry.";
    static final String FOREGROUND_UNKNOWN =
            "Blocked because the current phone app could not be verified for payment-app safety.";

    private static final Set<String> PAYMENT_PACKAGES = new HashSet<>(Arrays.asList(
            // Bangladesh
            "com.bkash.customerapp", "com.konasl.nagad", "com.dbbl.mbs.apps.main",
            "com.dbbl.nexuspay", "bd.com.upay.customer", "com.upay.customer",
            "com.surecash.userapp", "com.surecash.customer", "com.mcash.customer",
            "com.mycash.customer", "com.islamibank.cellfin", "com.bracbank.astha",
            "com.thecitybank.citytouch", "com.ebl.skybanking",
            // South Asia
            "net.one97.paytm", "com.phonepe.app", "com.google.android.apps.nbu.paisa.user",
            "in.org.npci.upiapp", "com.hdfcbank.payzapp", "com.mobikwik_new",
            "com.freecharge.android",
            // International wallets and payment apps
            "com.google.android.apps.walletnfcrel", "com.samsung.android.spay",
            "com.samsung.android.spaylite", "com.paypal.android.p2pmobile", "com.venmo",
            "com.squareup.cash", "com.zellepay", "com.transferwise.android",
            "com.revolut.revolut", "com.eg.android.alipaygphone", "com.globe.gcash.android",
            "com.paymaya", "jp.ne.paypay.android.app", "my.com.tngdigital.ewallet", "id.dana"
    ));

    private static final Set<String> PAYMENT_BRANDS = new HashSet<>(Arrays.asList(
            "bkash", "bikash", "বিকাশ", "nagad", "নগদ", "রকেট", "upay", "upai", "উপায়", "উপায়",
            "surecash", "শিওরক্যাশ", "mcash", "mycash", "cellfin", "nexuspay", "citytouch",
            "skybanking", "astha", "payzapp", "mobikwik", "freecharge", "paytm", "পেটিএম", "पेटीएम",
            "phonepe", "फोनपे", "bhim", "gpay", "paypal", "পেপাল", "পেপैल", "पेपैल", "venmo", "zelle", "wise",
            "revolut", "alipay", "支付宝", "gcash", "paymaya", "maya", "paypay", "unionpay", "amazonpay",
            "tngwallet", "tngdigital", "easypaisa", "jazzcash", "sadapay", "nayapay",
            "esewa", "khalti", "mpesa", "pesa", "airtelmoney", "opay", "palmpay", "paga",
            "moniepoint", "papara", "coinsph"
    ));

    private static final Set<String> FINANCE_WORDS = new HashSet<>(Arrays.asList(
            "pay", "payment", "payments", "wallet", "wallets", "bank", "banking", "finance",
            "financial", "fintech", "upi", "cash", "money", "pesa", "moneytransfer", "mobilebanking", "mobilemoney",
            "paymentgateway", "পেমেন্ট", "ওয়ালেট", "ওয়ালেট", "ব্যাংক", "ব্যাংকিং", "ক্যাশ", "টাকা",
            "भुगतान", "वॉलेट", "बैंक", "बैंकिंग", "पैसा", "यूपीआई"
    ));

    private MobileAppSafety() {}

    static boolean isPaymentApp(String packageName, String label, int category) {
        // Android's ApplicationInfo categories do not include a finance category;
        // classify financial apps by package and visible label instead.
        String pkg = normalize(packageName);
        String name = normalize(label);
        if (PAYMENT_PACKAGES.contains(pkg)) return true;

        Set<String> pkgTokens = tokens(pkg);
        Set<String> nameTokens = tokens(name);
        if (intersects(pkgTokens, FINANCE_WORDS) || intersects(nameTokens, FINANCE_WORDS)) return true;
        if (intersects(pkgTokens, PAYMENT_BRANDS) || intersects(nameTokens, PAYMENT_BRANDS)) return true;

        // Catch branded suffixes (for example, "bKash Customer App") without
        // treating ambiguous fragments such as the word "otherwise" as payment apps.
        for (String token : union(pkgTokens, nameTokens)) {
            for (String brand : PAYMENT_BRANDS) {
                if (brand.length() >= 5 && token.startsWith(brand)) {
                    String suffix = token.substring(brand.length());
                    if (suffix.equals("app") || suffix.equals("mobile") || suffix.equals("wallet")
                            || suffix.equals("bank") || suffix.equals("banking")
                            || suffix.equals("customer") || suffix.equals("payment")) {
                        return true;
                    }
                }
                if (token.contains("bank") || token.startsWith("wallet") || token.startsWith("banking") || token.startsWith("payment")
                        || token.startsWith("finance") || token.startsWith("financial")
                        || token.startsWith("fintech") || token.startsWith("upi")
                        || (token.length() >= 5 && (token.startsWith("pay") || token.endsWith("pay")
                        || token.endsWith("payapp") || token.endsWith("paywallet")
                        || token.endsWith("paymobile") || token.endsWith("paynow")))) {
                    return true;
                }
            }
        }

        // Rocket and Tap are short/ambiguous labels. Match Rocket only as a standalone
        // payment-app label or with finance-specific suffixes, never "Rocket League".
        if (nameTokens.contains("rocket")) {
            boolean rocketAppLabel = true;
            Set<String> allowedRocketWords = new HashSet<>(Arrays.asList(
                    "rocket", "app", "mobile", "wallet", "payment", "bank", "banking", "dbbl", "by"
            ));
            for (String token : nameTokens) {
                if (!allowedRocketWords.contains(token)) {
                    rocketAppLabel = false;
                    break;
                }
            }
            if (rocketAppLabel) return true;
        }
        if (nameTokens.contains("tap") && nameTokens.size() == 1) return true;
        String compactName = compact(name);
        if (compactName.equals("rocketapp") || compactName.equals("rocketmobile")
                || compactName.equals("rocketbydbbl") || compactName.equals("রকেট")) return true;
        if (compactName.equals("tapwallet") || compactName.equals("tappay")
                || compactName.equals("tapcash") || compactName.equals("tappayment")) return true;
        return false;
    }

    static boolean isPaymentApp(String packageName, String label) {
        return isPaymentApp(packageName, label, ApplicationInfo.CATEGORY_UNDEFINED);
    }

    static boolean hasUsageAccess(Context context) {
        try {
            AppOpsManager appOps = (AppOpsManager) context.getSystemService(Context.APP_OPS_SERVICE);
            if (appOps == null) return false;
            return appOps.checkOpNoThrow(
                    AppOpsManager.OPSTR_GET_USAGE_STATS,
                    Process.myUid(),
                    context.getPackageName()
            ) == AppOpsManager.MODE_ALLOWED;
        } catch (Exception ignored) {
            return false;
        }
    }

    /** Returns the latest resumed package, or an empty string when permission/state is unknown. */
    static String currentForegroundPackage(Context context) {
        if (!hasUsageAccess(context)) return "";
        try {
            UsageStatsManager manager = (UsageStatsManager) context.getSystemService(Context.USAGE_STATS_SERVICE);
            if (manager == null) return "";
            long now = System.currentTimeMillis();
            // Re-query on every protected action. A stale positive cache could miss a fast
            // switch from a safe app into a payment app. A day-long window also covers apps
            // that have stayed in the foreground for hours; missing history fails closed.
            UsageEvents events = manager.queryEvents(now - 24L * 60L * 60L * 1000L, now);
            if (events == null) return "";

            Set<String> resumedPackages = new HashSet<>();
            UsageEvents.Event event = new UsageEvents.Event();
            while (events.hasNextEvent()) {
                events.getNextEvent(event);
                String pkg = event.getPackageName();
                if (pkg == null || pkg.trim().isEmpty()) continue;
                int type = event.getEventType();
                if (type == UsageEvents.Event.ACTIVITY_RESUMED
                        || type == UsageEvents.Event.MOVE_TO_FOREGROUND) {
                    resumedPackages.add(pkg);
                } else if (type == UsageEvents.Event.ACTIVITY_PAUSED
                        || type == UsageEvents.Event.ACTIVITY_STOPPED
                        || type == UsageEvents.Event.MOVE_TO_BACKGROUND) {
                    resumedPackages.remove(pkg);
                }
            }
            // Multi-window/multi-resume states are ambiguous for coordinate control.
            return resumedPackages.size() == 1 ? resumedPackages.iterator().next() : "";
        } catch (Exception ignored) {
            return "";
        }
    }

    private static String normalize(String value) {
        return Normalizer.normalize(value == null ? "" : value, Normalizer.Form.NFKC)
                .toLowerCase(Locale.ROOT).trim();
    }

    private static String compact(String value) {
        return normalize(value).replaceAll("[^\\p{L}\\p{N}\\p{M}]", "");
    }

    private static Set<String> tokens(String value) {
        String normalized = normalize(value);
        if (normalized.isEmpty()) return new HashSet<>();
        return new HashSet<>(Arrays.asList(normalized.split("[^\\p{L}\\p{N}\\p{M}]+")));
    }

    private static boolean intersects(Set<String> left, Set<String> right) {
        for (String token : left) if (right.contains(token)) return true;
        return false;
    }

    private static Set<String> union(Set<String> left, Set<String> right) {
        Set<String> result = new HashSet<>(left);
        result.addAll(right);
        return result;
    }
}
