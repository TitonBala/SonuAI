"""Shared fail-closed policy for keeping payment apps out of phone discovery/control.

Android also filters ``ApplicationInfo.CATEGORY_FINANCE`` before app sync. This
module protects the desktop bridge and older/stale app-sync records using the
package/name/category data that the companion sends.
"""
from __future__ import annotations

import unicodedata
from typing import Any

PAYMENT_APP_BLOCK_MESSAGE = (
    "Mobile-payment and financial apps are excluded from SonuAI Mobile discovery, "
    "sync, launch, search, and control."
)

# Known package IDs for payment/wallet products and popular mobile banking apps.
# The category/name heuristics below intentionally cover additional apps and OEM variants.
PAYMENT_APP_PACKAGES = frozenset({
    # Bangladesh
    "com.bkash.customerapp",
    "com.konasl.nagad",
    "com.dbbl.mbs.apps.main",       # DBBL Rocket
    "com.dbbl.nexuspay",
    "bd.com.upay.customer",
    "com.upay.customer",
    "com.surecash.userapp",
    "com.surecash.customer",
    "com.mcash.customer",
    "com.mycash.customer",
    "com.islamibank.cellfin",
    "com.bracbank.astha",
    "com.thecitybank.citytouch",
    "com.ebl.skybanking",
    # South Asia
    "net.one97.paytm",
    "com.phonepe.app",
    "com.google.android.apps.nbu.paisa.user",
    "in.org.npci.upiapp",           # BHIM
    "com.hdfcbank.payzapp",
    "com.mobikwik_new",
    "com.freecharge.android",
    # International wallets / payment apps
    "com.google.android.apps.walletnfcrel",
    "com.samsung.android.spay",
    "com.samsung.android.spaylite",
    "com.paypal.android.p2pmobile",
    "com.venmo",
    "com.squareup.cash",
    "com.zellepay",
    "com.transferwise.android",
    "com.revolut.revolut",
    "com.eg.android.alipaygphone",
    "com.globe.gcash.android",
    "com.paymaya",
    "jp.ne.paypay.android.app",
    "my.com.tngdigital.ewallet",
    "id.dana",
})

# Brand tokens are compared against both package segments and app-label tokens.
# Deliberately omit ambiguous super-apps (for example, WeChat) that are not
# payment apps in their own right and should remain usable for their other functions.
_PAYMENT_BRAND_TOKENS = frozenset({
    "bkash", "bikash", "বিকাশ",
    "nagad", "নগদ",
    "upay", "upai", "উপায়", "উপায়",
    "surecash", "শিওরক্যাশ", "mcash", "mycash", "cellfin", "nexuspay",
    "citytouch", "skybanking", "astha", "payzapp", "mobikwik", "freecharge",
    "paytm", "पेटीएम", "phonepe", "फोनपे", "bhim", "gpay",
    "paypal", "पेपैल", "venmo", "zelle", "wise", "revolut", "alipay",
    "支付宝", "gcash", "paymaya", "maya", "paypay", "unionpay", "amazonpay",
    "tngwallet", "tngdigital", "easypaisa", "jazzcash", "sadapay", "nayapay",
    "esewa", "khalti", "mpesa", "airtelmoney", "opay", "palmpay", "paga",
    "moniepoint", "papara", "coinsph", "mycash", "cellfin",
})

_FINANCE_WORDS = frozenset({
    "pay", "payment", "payments", "wallet", "wallets", "bank", "banking",
    "finance", "financial", "fintech", "upi", "cash", "money", "moneytransfer",
    "mobilebanking", "mobilemoney", "paymentgateway",
    "পেমেন্ট", "ওয়ালেট", "ওয়ালেট", "ব্যাংক", "ব্যাংকিং", "ক্যাশ", "টাকা",
    "भुगतान", "वॉलेट", "बैंक", "बैंकिंग", "पैसा", "यूपीआई",
})

# Rocket and Tap are short/ambiguous words, so only the known app label/package
# forms are matched; e.g. the unrelated "Rocket League" game is not blocked.
_ROCKET_LABELS = frozenset({"rocketapp", "rocketmobile", "rocketbydbbl", "রকেট"})
_TAP_LABELS = frozenset({"tap", "tapwallet", "tappay", "tapcash", "tappayment", "tapmoney"})
_FINANCE_CATEGORY_MARKERS = frozenset({"finance", "financial", "bank", "banking", "payment", "payments"})

def _normalise(value: Any) -> str:
    return unicodedata.normalize("NFKC", str(value or "")).casefold().strip()


def _tokens(value: Any) -> set[str]:
    """Split on punctuation while preserving Unicode combining marks (e.g. Bangla)."""
    words: set[str] = set()
    current: list[str] = []
    for char in _normalise(value):
        if unicodedata.category(char)[0] in {"L", "N", "M"}:
            current.append(char)
        else:
            if current:
                words.add("".join(current))
                current.clear()
    if current:
        words.add("".join(current))
    return words


def is_mobile_payment_app(
    package: Any = "",
    name: Any = "",
    category: Any = "",
) -> bool:
    """Return True for known or clearly finance/payment-classified mobile apps.

    Android's finance category is the primary catch-all for unfamiliar banking
    and wallet apps. Exact package/name markers are used for systems where that
    category is absent, including old sync payloads and direct package requests.
    """
    pkg = _normalise(package)
    label = _normalise(name)
    category_text = _normalise(category)
    if category_text in _FINANCE_CATEGORY_MARKERS or "finance" in _tokens(category_text):
        return True

    if pkg in PAYMENT_APP_PACKAGES:
        return True

    pkg_tokens = _tokens(pkg)
    label_tokens = _tokens(label)
    if pkg_tokens & _FINANCE_WORDS or label_tokens & _FINANCE_WORDS:
        return True

    # Catch common compound identifiers such as `mobilebanking`, `paymentsApp`,
    # and localized suffix/prefix variants without treating `pay` as a substring
    # of ordinary prose such as "display".
    for token in pkg_tokens | label_tokens:
        if token.startswith(("wallet", "banking", "payment", "finance", "financial", "fintech", "upi")):
            return True
        if "bank" in token:
            return True
        if len(token) >= 5 and (
            token.startswith("pay")
            or token.endswith(("pay", "payapp", "paywallet", "paymobile", "paynow"))
        ):
            return True
        if token in _ROCKET_LABELS:
            return True
        if token == "rocket" and label_tokens and label_tokens.issubset(
            {"rocket", "app", "mobile", "wallet", "payment", "bank", "banking", "dbbl", "by"}
        ):
            return True
        if token in _TAP_LABELS:
            if token != "tap" or (label_tokens and label_tokens.issubset(
                {"tap", "app", "mobile", "wallet", "pay", "payment", "cash"}
            )):
                return True

    if pkg_tokens & _PAYMENT_BRAND_TOKENS or label_tokens & _PAYMENT_BRAND_TOKENS:
        return True

    # App labels often suffix a brand with "app", "mobile", or "customer".
    # Match those well-known brand prefixes while avoiding short ambiguous names.
    suffixes = ("app", "mobile", "wallet", "bank", "banking", "customer", "payment")
    for token in pkg_tokens | label_tokens:
        if any(token.startswith(brand) and token[len(brand):] in suffixes
               for brand in _PAYMENT_BRAND_TOKENS if len(brand) >= 5):
            return True

    return False


def filter_mobile_payment_apps(apps: Any) -> list[dict[str, Any]]:
    """Return valid app records only, excluding payment/financial entries."""
    if not isinstance(apps, list):
        return []
    filtered: list[dict[str, Any]] = []
    for item in apps:
        if not isinstance(item, dict):
            continue
        package = str(item.get("package") or "").strip()
        name = str(item.get("name") or item.get("label") or "").strip()
        category = item.get("category") or item.get("app_category") or ""
        if not package or is_mobile_payment_app(package, name, category):
            continue
        filtered.append(item)
    return filtered
