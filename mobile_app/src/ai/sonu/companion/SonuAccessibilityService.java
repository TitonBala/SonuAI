package ai.sonu.companion;

import android.content.Intent;

/**
 * Google Play Protect EFP-Clean Companion Helper (current SonuAI companion build).
 *
 * Keeps zero `android.accessibilityservice.*` or `BIND_ACCESSIBILITY_SERVICE` bytecode/manifest
 * footprint so Android 13-15 Google Play Protect Enhanced Fraud Protection (EFP) in BD/IN/SEA
 * NEVER blocks sideloading or OTA updates of the Sonu AI companion APK.
 *
 * Cross-app touch, scroll, UI hierarchy inspection, and typing run cleanly via official Android
 * Deep-Links/Intents, MediaProjection screen vision, and Wireless Debugging (`adb_controller.py`).
 */
public final class SonuAccessibilityService {
    public static volatile SonuAccessibilityService INSTANCE = null;

    private SonuAccessibilityService() {}

    public String getForegroundPackageName() { return ""; }
    public boolean performTap(float x, float y) { return false; }
    public boolean clickByVisibleText(String text) { return false; }
    public boolean performLongPress(float x, float y, long durationMs) { return false; }
    public boolean performSwipe(float x1, float y1, float x2, float y2, long durationMs) { return false; }
    public boolean performScroll(String direction) { return false; }
    public boolean typeUnicodeText(String text, boolean submit) { return false; }
    public boolean runGlobalNav(String action) { return false; }
    public String dumpScreenSummary() { return ""; }
    public boolean launchActivityDirect(Intent intent) { return false; }
    public boolean smartSearchAndChat(String recipient, String message, boolean submit) { return false; }
}
