package ai.sonu.companion;

import android.animation.ObjectAnimator;
import android.app.AlertDialog;
import android.Manifest;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.media.AudioManager;
import android.media.projection.MediaProjectionManager;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.provider.OpenableColumns;
import android.provider.Settings;
import android.text.Editable;
import android.text.TextUtils;
import android.text.TextWatcher;
import android.util.Base64;
import android.util.Size;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.ScaleGestureDetector;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.HorizontalScrollView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.appcompat.app.AppCompatActivity;
import androidx.camera.core.Camera;
import androidx.camera.core.CameraSelector;
import androidx.camera.core.ImageAnalysis;
import androidx.camera.core.ImageProxy;
import androidx.camera.core.Preview;
import androidx.camera.lifecycle.ProcessCameraProvider;
import androidx.camera.view.PreviewView;
import androidx.core.app.ActivityCompat;
import androidx.core.content.ContextCompat;

import com.google.common.util.concurrent.ListenableFuture;
import com.google.mlkit.vision.barcode.BarcodeScanner;
import com.google.mlkit.vision.barcode.BarcodeScannerOptions;
import com.google.mlkit.vision.barcode.BarcodeScanning;
import com.google.mlkit.vision.barcode.common.Barcode;
import com.google.mlkit.vision.common.InputImage;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Sonu AI Agent v2.5.0 — Flagship Android Companion
 * - Mandatory 2-Step Onboarding Gate: (1) Language Picker [EN / BN / HI] -> (2) Live QR Camera Gate (Locked until paired!)
 * - Top-Header Master ON/OFF Power Button (controls 100% of mobile agent services & streams)
 * - Tri-Lingual Dynamic UI (English · বাংলা · हिन्दी)
 * - Pro Customization Studio (Voice Mode, Jitter Buffer, Mic Boost, Audio Target, Vision Quality, Trackpad Speed, Custom Quick Actions)
 */
public class MainActivity extends AppCompatActivity {
    public static volatile MainActivity CURRENT = null;
    public static volatile boolean IS_RESUMED = false;
    private static final int REQ_PERMS = 201;
    private static final int REQ_SCREEN_CAPTURE = 202;
    private static final int REQ_QR_SCANNER = 203;
    private static final int REQ_PICK_FILE = 204;
    private static final int REQ_GATE_CAMERA = 205;
    private static final int REQ_QR_UNBIND_VERIFY = 206;
    private static final int REQ_REQUEST_CAMERA = 207;
    private String pendingRequestedCameraFacing = "";

    // Onboarding Gate CameraX state
    private PreviewView gatePreviewView;
    private Button gatePermBtn;
    private ExecutorService gateCamExecutor;
    private BarcodeScanner gateBarcodeScanner;
    private ProcessCameraProvider gateCameraProvider;
    private Camera gateActiveCam;
    private boolean gateTorchOn = false;
    private final AtomicBoolean gateQrMatched = new AtomicBoolean(false);
    private boolean inQrGateMode = false;
    private boolean dashboardMounted = false;

    // Dashboard Views
    private SonuLiveAvatarView avatarView;
    private Button btnMasterPower;
    private Button btnSyncHeader;
    private Button btnMenuThreeDot;
    private TextView standbyBanner;
    private FrameLayout pageContainer;
    private FrameLayout sidebarOverlay;
    private View sidebarScrim;
    private LinearLayout sidebarPanel;
    private boolean sidebarOpen = false;
    private TextView statusLabel;
    private TextView routeLabel;
    private TextView pcHealthLabel;
    private TextView activeTaskPillView;
    private TextView voiceModeHintView;
    private Button accHomeBannerBtn;
    private TextView accStatusBannerView;
    private Button btnOverlayPerm;
    private EditText pairUrlInput;
    private EditText chatInput;
    private TextView chatHistoryView;
    private String savedChatLog = "";
    private LinearLayout quickActionsRow;
    private String lastQuickActionsSig = "";

    private Button btnMic;
    private Button btnSpeaker;
    private Button btnBargeIn;
    private Button btnScreen;
    private Button btnCamBack;
    private Button btnCamFront;
    private Button btnVideoRecord;
    private Button btnBatteryStatus;
    private TextView assistantSetupBadge;
    private LinearLayout appsGridContainer;
    private TextView dropStatusText;
    private ImageView pcLiveScreenView;
    private FrameLayout pcMonitorFrame;
    private TextView pcScreenHintView;
    private Button btnTogglePcLiveScreen;
    private Button btnZoomResetLabel;
    private Button btnArrowModeToggle;
    // STRICT DEFAULT = FALSE: Live PC Screen NEVER consumes bandwidth unless user turns it ON!
    private volatile boolean pcLiveScreenEnabled = false;
    private volatile boolean pcArrowPansZoomedView = true;
    private float pcScreenZoom = 1.0f;
    private float pcScreenPanX = 0f;
    private float pcScreenPanY = 0f;
    private ScaleGestureDetector pcScaleDetector;
    private TextView adbStatusTextView;
    private TextView paymentGuardStatusView;
    private final AtomicBoolean pcStreamBusy = new AtomicBoolean(false);
    private boolean arrowHoldActive = false;

    private static final int TOTAL_SECTIONS = 6;
    private final View[] tabPages = new View[TOTAL_SECTIONS];
    private final Button[] navButtons = new Button[TOTAL_SECTIONS];
    private int activeTab = 0;

    private float lastTouchX = 0f;
    private float lastTouchY = 0f;
    private long touchDownMs = 0L;
    private boolean movedDuringTouch = false;

    private final Handler uiHandler = new Handler(Looper.getMainLooper());
    private boolean alive = false;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (!PairingSecretStore.migrateLegacyCredentials(this)) {
            Toast.makeText(this,
                    "Saved pairing credentials could not be migrated securely. Please pair again.",
                    Toast.LENGTH_LONG).show();
        }
        CURRENT = this;
        alive = true;
        applyKeepScreenAwakePref();
        renderOnboardingOrDashboard();
        scheduleUiRefresh();
        schedulePcScreenStream();
    }

    @Override
    protected void onResume() {
        super.onResume();
        CURRENT = this;
        IS_RESUMED = true;
        refreshPaymentGuardStatus();
    }

    @Override
    protected void onPause() {
        IS_RESUMED = false;
        arrowHoldActive = false;
        super.onPause();
    }

    private void refreshPaymentGuardStatus() {
        if (paymentGuardStatusView == null) return;
        boolean enabled = MobileAppSafety.hasUsageAccess(this);
        paymentGuardStatusView.setText(enabled
                ? "✅ Usage Access is enabled. Payment-app filtering is active; screen and app controls fail closed whenever the foreground app cannot be verified."
                : "⚠️ Payment-app protection needs Usage Access. Until enabled, remote app, screen-read and touch controls fail closed. Only the current foreground app is checked; usage history is not stored.");
        paymentGuardStatusView.setTextColor(Color.parseColor(enabled ? "#6EE7B7" : "#FDE68A"));
    }

    private void schedulePcScreenStream() {
        uiHandler.postDelayed(new Runnable() {
            @Override
            public void run() {
                if (!alive) return;
                SonuBridgeService svcCheck = SonuBridgeService.INSTANCE;
                boolean voiceActiveNow = svcCheck != null && (svcCheck.micStreaming || svcCheck.speakerStreaming);
                boolean fastWifiScreen = svcCheck != null && "wifi".equals(svcCheck.networkType)
                        && !svcCheck.weakNetworkDetected;
                if (dashboardMounted
                        && activeTab == 3
                        && pcLiveScreenEnabled
                        && AppStrings.isAgentMasterOn(MainActivity.this)
                        && pcLiveScreenView != null) {
                    if (pcStreamBusy.compareAndSet(false, true)) {
                        new Thread(() -> {
                            try {
                                SonuBridgeService s = SonuBridgeService.INSTANCE;
                                boolean canStream = s != null && (s.connected || s.wsConnected
                                        || (s.baseUrl != null && !s.baseUrl.isEmpty()));
                                if (canStream && pcLiveScreenEnabled) {
                                    byte[] jpg = s.fetchPcScreenFrameBytes();
                                    if (jpg != null && jpg.length > 120 && pcLiveScreenEnabled) {
                                        final Bitmap bmp = BitmapFactory.decodeByteArray(jpg, 0, jpg.length);
                                        if (bmp != null) {
                                            uiHandler.post(() -> {
                                                if (!pcLiveScreenEnabled) return;
                                                if (pcLiveScreenView != null) {
                                                    pcLiveScreenView.setImageBitmap(bmp);
                                                }
                                                if (pcScreenHintView != null) {
                                                    pcScreenHintView.setVisibility(View.GONE);
                                                }
                                            });
                                        }
                                    } else {
                                        final String screenError = s.pcScreenError;
                                        final boolean missingEndpoint = s.pcScreenEndpointMissing;
                                        uiHandler.post(() -> {
                                            if (pcScreenHintView == null || !pcLiveScreenEnabled) return;
                                            pcScreenHintView.setVisibility(View.VISIBLE);
                                            String hint;
                                            if (missingEndpoint || "endpoint_missing".equals(screenError)) {
                                                hint = "⚠️ Update PC Sonu AI to a compatible version\nfor Live Desktop Screen support.";
                                            } else if ("screen_consent_required".equals(screenError)) {
                                                hint = "Allow screen capture in PC Sonu AI privacy settings, then retry.";
                                            } else if ("screen_capture_unavailable".equals(screenError)) {
                                                hint = "PC screen capture is unavailable. Check display/session and screen-sharing consent.";
                                            } else if ("invalid_pairing_credentials".equals(screenError)) {
                                                hint = "Pairing was rejected. Re-pair the phone with PC Sonu AI.";
                                            } else if ("device_locked".equals(screenError)) {
                                                hint = "Unlock the PC and retry live screen sharing.";
                                            } else if ("network_error".equals(screenError)) {
                                                hint = "Can't reach the PC. Check that both devices are online and paired.";
                                            } else if (screenError != null && screenError.startsWith("http_")) {
                                                hint = "PC screen request failed (" + screenError + "). Check connection and retry.";
                                            } else {
                                                hint = "No PC screen frame received. Check that the PC is awake, paired, and screen sharing is allowed.";
                                            }
                                            pcScreenHintView.setText(hint);
                                            pcScreenHintView.setTextColor(Color.parseColor("#FDE68A"));
                                        });
                                    }
                                } else if (pcLiveScreenEnabled) {
                                    uiHandler.post(() -> {
                                        if (pcScreenHintView == null || !pcLiveScreenEnabled) return;
                                        pcScreenHintView.setVisibility(View.VISIBLE);
                                        pcScreenHintView.setText("Can't reach the PC yet. Confirm Sonu AI is open and the phone is paired.");
                                        pcScreenHintView.setTextColor(Color.parseColor("#FDE68A"));
                                    });
                                }
                            } catch (Exception ignored) {
                            } finally {
                                pcStreamBusy.set(false);
                            }
                        }).start();
                    }
                }
                // HD is fluid on strong Wi-Fi; slower pacing limits cellular data and preserves voice.
                long nextDelayMs = !pcLiveScreenEnabled ? 500L
                        : (voiceActiveNow ? (fastWifiScreen ? 820L : 1100L)
                        : (fastWifiScreen ? 360L : 900L));
                uiHandler.postDelayed(this, nextDelayMs);
            }
        }, 320);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleIncomingIntent(intent);
    }

    /**
     * Strict 2-Step Launch Gate:
     * Step 1: Must choose language (English / বাংলা / हिन्दी) on first open.
     * Step 2: Camera opens for QR scanning; NO inner app functions are visible until QR scan completes!
     */
    private void renderOnboardingOrDashboard() {
        if (!AppStrings.isLanguageSelected(this)) {
            dashboardMounted = false;
            inQrGateMode = false;
            stopGateCamera();
            showStep1LanguagePickerScreen();
            return;
        }
        // Check if deep-link intent already carries a valid QR pairing URL (only auto-pair if NOT already locked!)
        Intent in = getIntent();
        if (!AppStrings.isQrPairingCompleted(this) && in != null && in.getData() != null) {
            String deep = in.getData().toString();
            if (deep.contains("/pair") || deep.startsWith("sonu://") || deep.startsWith("sonulink://") || deep.contains("SonuPair_")) {
                AppStrings.setQrPairingCompleted(this, true);
            }
        }
        if (!AppStrings.isQrPairingCompleted(this)) {
            dashboardMounted = false;
            inQrGateMode = true;
            showStep2MandatoryQrScannerGate();
            return;
        }
        // Both Onboarding Gates passed -> Unlock full 5-tab Sonu AI Agent!
        inQrGateMode = false;
        stopGateCamera();
        buildFiveTabSuperAppUI();
        dashboardMounted = true;
        requestNotificationPermissionPolitely();
        handleIncomingIntent(getIntent());
        if (AppStrings.isAgentMasterOn(this)) {
            startBridgeService(null, null);
        }
    }

    // ==================================================================
    // STEP 1: FIRST-OPEN LANGUAGE PICKER (English · বাংলা · हिन्दी)
    // ==================================================================
    private void showStep1LanguagePickerScreen() {
        ScrollView sv = new ScrollView(this);
        sv.setFillViewport(true);
        sv.setBackgroundColor(Color.parseColor("#120C16"));

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER);
        root.setPadding(dp(22), dp(36), dp(22), dp(32));

        SonuLiveAvatarView heroAvatar = new SonuLiveAvatarView(this);
        heroAvatar.setLiveState(true, true, true);
        LinearLayout.LayoutParams avLp = new LinearLayout.LayoutParams(dp(96), dp(96));
        avLp.bottomMargin = dp(16);
        root.addView(heroAvatar, avLp);

        TextView pill = new TextView(this);
        pill.setText("SONU AI AGENT · v" + BuildConfig.SONUAI_VERSION);
        pill.setTextColor(Color.parseColor("#F9A8D4"));
        pill.setTextSize(11.5f);
        pill.setTypeface(Typeface.DEFAULT_BOLD);
        pill.setPadding(dp(14), dp(5), dp(14), dp(5));
        GradientDrawable pillBg = new GradientDrawable();
        pillBg.setColor(Color.parseColor("#2A1533"));
        pillBg.setCornerRadius(dp(99));
        pillBg.setStroke(dp(1), Color.parseColor("#F472B6"));
        pill.setBackground(pillBg);
        LinearLayout.LayoutParams pillLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        pillLp.bottomMargin = dp(14);
        root.addView(pill, pillLp);

        TextView title = new TextView(this);
        title.setText("Choose Your Language\nআপনার ভাষা বেছে নিন · अपनी भाषा चुनें");
        title.setTextColor(Color.parseColor("#FDF2F8"));
        title.setTextSize(19f);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setGravity(Gravity.CENTER);
        title.setLineSpacing(dp(3), 1f);
        root.addView(title);

        TextView sub = new TextView(this);
        sub.setText("Step 1 of 2 · You can change this anytime in Customize");
        sub.setTextColor(Color.parseColor("#94A3B8"));
        sub.setTextSize(12.5f);
        sub.setGravity(Gravity.CENTER);
        sub.setPadding(0, dp(8), 0, dp(24));
        root.addView(sub);

        root.addView(makeLanguageOptionCard(
                "🇬🇧  English",
                "Continue with full English interface",
                "#DB2777",
                "en"));
        root.addView(makeLanguageOptionCard(
                "🇧🇩  বাংলা (Bengali)",
                "সম্পূর্ণ বাংলা ইন্টারফেসে এগিয়ে যান",
                "#9333EA",
                "bn"));
        root.addView(makeLanguageOptionCard(
                "🇮🇳  हिन्दी (Hindi)",
                "संपूर्ण हिन्दी इंटरफ़ेस में आगे बढ़ें",
                "#0284C7",
                "hi"));

        sv.addView(root);
        setContentView(sv);
    }

    private View makeLanguageOptionCard(String mainTitle, String subtitle, String accentHex, final String langCode) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.HORIZONTAL);
        card.setGravity(Gravity.CENTER_VERTICAL);
        card.setPadding(dp(18), dp(16), dp(18), dp(16));

        GradientDrawable bg = new GradientDrawable();
        bg.setColor(Color.parseColor("#1C1224"));
        bg.setCornerRadius(dp(18));
        bg.setStroke(dp(2), Color.parseColor(accentHex));
        card.setBackground(bg);

        LinearLayout txtCol = new LinearLayout(this);
        txtCol.setOrientation(LinearLayout.VERTICAL);
        txtCol.setLayoutParams(new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));

        TextView t1 = new TextView(this);
        t1.setText(mainTitle);
        t1.setTextColor(Color.WHITE);
        t1.setTextSize(16.5f);
        t1.setTypeface(Typeface.DEFAULT_BOLD);
        txtCol.addView(t1);

        TextView t2 = new TextView(this);
        t2.setText(subtitle);
        t2.setTextColor(Color.parseColor("#CBD5E1"));
        t2.setTextSize(12.5f);
        t2.setPadding(0, dp(3), 0, 0);
        txtCol.addView(t2);

        card.addView(txtCol);

        TextView arrow = new TextView(this);
        arrow.setText("➜");
        arrow.setTextColor(Color.parseColor("#F9A8D4"));
        arrow.setTextSize(20f);
        arrow.setTypeface(Typeface.DEFAULT_BOLD);
        card.addView(arrow);

        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.bottomMargin = dp(14);
        card.setLayoutParams(lp);

        card.setOnClickListener(v -> {
            vibrateGentle();
            AppStrings.setLang(this, langCode);
            renderOnboardingOrDashboard();
        });
        return card;
    }

    // ==================================================================
    // STEP 2: MANDATORY FULL-SCREEN LIVE QR CAMERA GATE (LOCKED UNTIL PAIRED)
    // ==================================================================
    private void showStep2MandatoryQrScannerGate() {
        gateQrMatched.set(false);
        gateTorchOn = false;
        if (gateCamExecutor == null || gateCamExecutor.isShutdown()) {
            gateCamExecutor = Executors.newSingleThreadExecutor();
        }
        if (gateBarcodeScanner == null) {
            BarcodeScannerOptions opts = new BarcodeScannerOptions.Builder()
                    .setBarcodeFormats(Barcode.FORMAT_QR_CODE)
                    .build();
            gateBarcodeScanner = BarcodeScanning.getClient(opts);
        }

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.parseColor("#0D0812"));

        gatePreviewView = new PreviewView(this);
        root.addView(gatePreviewView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT));

        // Neon Rose Center QR Scan Target Box
        FrameLayout scanBox = new FrameLayout(this);
        GradientDrawable boxBg = new GradientDrawable();
        boxBg.setColor(Color.parseColor("#1AF472B6"));
        boxBg.setCornerRadius(dp(26));
        boxBg.setStroke(dp(3), Color.parseColor("#F472B6"));
        scanBox.setBackground(boxBg);
        FrameLayout.LayoutParams boxLp = new FrameLayout.LayoutParams(dp(258), dp(258));
        boxLp.gravity = Gravity.CENTER;
        root.addView(scanBox, boxLp);

        // Top Glass Header Overlay
        LinearLayout topHud = new LinearLayout(this);
        topHud.setOrientation(LinearLayout.VERTICAL);
        topHud.setGravity(Gravity.CENTER_HORIZONTAL);
        topHud.setPadding(dp(18), dp(36), dp(18), dp(20));
        topHud.setBackgroundColor(Color.parseColor("#CC120C16"));

        LinearLayout topBar = new LinearLayout(this);
        topBar.setOrientation(LinearLayout.HORIZONTAL);
        topBar.setGravity(Gravity.CENTER_VERTICAL);

        TextView stepPill = new TextView(this);
        stepPill.setText(AppStrings.t(this, "qr_gate_step"));
        stepPill.setTextColor(Color.parseColor("#F9A8D4"));
        stepPill.setTextSize(11f);
        stepPill.setTypeface(Typeface.DEFAULT_BOLD);
        topBar.addView(stepPill, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));

        Button btnSwitchLang = makeActionButton(AppStrings.t(this, "qr_change_lang"), "#2B1838", v -> {
            vibrateGentle();
            getSharedPreferences(AppStrings.PREFS_NAME, MODE_PRIVATE)
                    .edit().putBoolean(AppStrings.KEY_LANG_SELECTED, false).apply();
            renderOnboardingOrDashboard();
        });
        btnSwitchLang.setTextSize(11.5f);
        btnSwitchLang.setPadding(dp(10), dp(5), dp(10), dp(5));
        topBar.addView(btnSwitchLang);
        topHud.addView(topBar, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT));

        TextView title = new TextView(this);
        title.setText(AppStrings.t(this, "qr_gate_title"));
        title.setTextColor(Color.WHITE);
        title.setTextSize(18f);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setGravity(Gravity.CENTER);
        title.setPadding(0, dp(10), 0, dp(4));
        topHud.addView(title);

        TextView sub = new TextView(this);
        sub.setText(AppStrings.t(this, "qr_gate_sub"));
        sub.setTextColor(Color.parseColor("#CBD5E1"));
        sub.setTextSize(12.5f);
        sub.setGravity(Gravity.CENTER);
        topHud.addView(sub);

        FrameLayout.LayoutParams topLp = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        topLp.gravity = Gravity.TOP;
        root.addView(topHud, topLp);

        // Bottom Controls Overlay
        LinearLayout bottomHud = new LinearLayout(this);
        bottomHud.setOrientation(LinearLayout.VERTICAL);
        bottomHud.setGravity(Gravity.CENTER_HORIZONTAL);
        bottomHud.setPadding(dp(20), dp(16), dp(20), dp(30));
        bottomHud.setBackgroundColor(Color.parseColor("#CC120C16"));

        TextView lockNote = new TextView(this);
        lockNote.setText(AppStrings.t(this, "qr_gate_locked_note"));
        lockNote.setTextColor(Color.parseColor("#FBCFE8"));
        lockNote.setTextSize(12f);
        lockNote.setGravity(Gravity.CENTER);
        lockNote.setPadding(0, 0, 0, dp(12));
        bottomHud.addView(lockNote);

        gatePermBtn = makeActionButton(AppStrings.t(this, "qr_grant_cam_btn"), "#DB2777", v ->
                ActivityCompat.requestPermissions(this, new String[]{Manifest.permission.CAMERA}, REQ_GATE_CAMERA));
        LinearLayout.LayoutParams permLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        permLp.bottomMargin = dp(10);
        bottomHud.addView(gatePermBtn, permLp);

        final Button btnTorch = makeActionButton(AppStrings.t(this, "qr_flash_off"), "#271B36", null);
        btnTorch.setOnClickListener(v -> {
            if (gateActiveCam != null && gateActiveCam.getCameraInfo().hasFlashUnit()) {
                gateTorchOn = !gateTorchOn;
                gateActiveCam.getCameraControl().enableTorch(gateTorchOn);
                btnTorch.setText(AppStrings.t(this, gateTorchOn ? "qr_flash_on" : "qr_flash_off"));
            }
        });
        bottomHud.addView(btnTorch, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT));

        FrameLayout.LayoutParams btmLp = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        btmLp.gravity = Gravity.BOTTOM;
        root.addView(bottomHud, btmLp);

        setContentView(root);

        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            gatePermBtn.setVisibility(View.GONE);
            startGateCameraPreview();
        } else {
            gatePermBtn.setVisibility(View.VISIBLE);
            ActivityCompat.requestPermissions(this, new String[]{Manifest.permission.CAMERA}, REQ_GATE_CAMERA);
        }
    }

    private void startGateCameraPreview() {
        if (!inQrGateMode || gatePreviewView == null) return;
        ListenableFuture<ProcessCameraProvider> future = ProcessCameraProvider.getInstance(this);
        future.addListener(() -> {
            try {
                gateCameraProvider = future.get();
                Preview preview = new Preview.Builder().build();
                preview.setSurfaceProvider(gatePreviewView.getSurfaceProvider());

                ImageAnalysis analysis = new ImageAnalysis.Builder()
                        .setTargetResolution(new Size(1280, 720))
                        .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                        .build();
                analysis.setAnalyzer(gateCamExecutor, this::analyzeGateQrFrame);

                gateCameraProvider.unbindAll();
                gateActiveCam = gateCameraProvider.bindToLifecycle(
                        this, CameraSelector.DEFAULT_BACK_CAMERA, preview, analysis);
                if (gatePermBtn != null) gatePermBtn.setVisibility(View.GONE);
            } catch (Exception ignored) {
            }
        }, ContextCompat.getMainExecutor(this));
    }

    @androidx.annotation.OptIn(markerClass = androidx.camera.core.ExperimentalGetImage.class)
    private void analyzeGateQrFrame(@NonNull ImageProxy imageProxy) {
        if (!inQrGateMode || gateQrMatched.get() || imageProxy.getImage() == null || gateBarcodeScanner == null) {
            imageProxy.close();
            return;
        }
        InputImage img = InputImage.fromMediaImage(imageProxy.getImage(),
                imageProxy.getImageInfo().getRotationDegrees());
        gateBarcodeScanner.process(img)
                .addOnSuccessListener(barcodes -> {
                    for (Barcode bc : barcodes) {
                        String raw = bc.getRawValue();
                        if (raw != null && (raw.contains("/pair") || raw.startsWith("sonu://") || raw.contains("SonuPair_"))) {
                            if (gateQrMatched.compareAndSet(false, true)) {
                                final String scannedUrl = raw.trim();
                                uiHandler.post(() -> completeMandatoryQrOnboarding(scannedUrl));
                                return;
                            }
                        }
                    }
                })
                .addOnCompleteListener(t -> imageProxy.close());
    }

    private void completeMandatoryQrOnboarding(String scannedUrl) {
        vibrateGentle();
        stopGateCamera();
        AppStrings.setQrPairingCompleted(this, true);
        AppStrings.setAgentMasterOn(this, true);
        Toast.makeText(this, AppStrings.t(this, "qr_pair_success"), Toast.LENGTH_SHORT).show();
        inQrGateMode = false;
        buildFiveTabSuperAppUI();
        dashboardMounted = true;
        requestNotificationPermissionPolitely();
        applyPairingUrl(scannedUrl);
    }

    private void stopGateCamera() {
        try {
            if (gateCameraProvider != null) {
                gateCameraProvider.unbindAll();
                gateCameraProvider = null;
            }
            gateActiveCam = null;
        } catch (Exception ignored) {
        }
    }

    @Override
    public void onBackPressed() {
        // Strict Security Gate: NEVER expose inner dashboard before QR pairing completes!
        if (!AppStrings.isLanguageSelected(this) || !AppStrings.isQrPairingCompleted(this)) {
            stopGateCamera();
            finishAffinity();
            return;
        }
        if (sidebarOpen) {
            closeSidebarDrawer();
            return;
        }
        if (activeTab != 0) {
            selectTab(0);
            return;
        }
        super.onBackPressed();
    }

    private void requestNotificationPermissionPolitely() {
        if (Build.VERSION.SDK_INT >= 33) {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS)
                    != PackageManager.PERMISSION_GRANTED) {
                ActivityCompat.requestPermissions(this,
                        new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQ_PERMS);
            }
        }
    }

    private boolean ensurePermission(String perm, String reasonMessage) {
        if (ContextCompat.checkSelfPermission(this, perm) == PackageManager.PERMISSION_GRANTED) {
            return true;
        }
        Toast.makeText(this, reasonMessage, Toast.LENGTH_SHORT).show();
        ActivityCompat.requestPermissions(this, new String[]{perm}, REQ_PERMS);
        return false;
    }

    private boolean ensureAgentMasterActive() {
        if (AppStrings.isAgentMasterOn(this)) return true;
        Toast.makeText(this, AppStrings.t(this, "agent_off_banner"), Toast.LENGTH_SHORT).show();
        return false;
    }

    private void handleIncomingIntent(Intent intent) {
        if (intent == null) return;
        Uri data = intent.getData();
        if (data != null) {
            applyPairingUrl(data.toString());
        }
        if (intent.getBooleanExtra("request_screen_share", false) && AppStrings.isQrPairingCompleted(this)) {
            intent.removeExtra("request_screen_share");
            if (ensureAgentMasterActive()) requestScreenCapture();
        }
        if (intent.getBooleanExtra("request_camera", false) && AppStrings.isQrPairingCompleted(this)) {
            intent.removeExtra("request_camera");
            if (!ensureAgentMasterActive()) return;
            String facing = intent.getStringExtra("request_camera_facing");
            pendingRequestedCameraFacing = "front".equalsIgnoreCase(facing) ? "front" : "back";
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA)
                    == PackageManager.PERMISSION_GRANTED) {
                SonuBridgeService service = SonuBridgeService.INSTANCE;
                if (service != null) {
                    service.switchCamera(pendingRequestedCameraFacing);
                    pendingRequestedCameraFacing = "";
                    refreshUiState();
                }
            } else {
                Toast.makeText(this, AppStrings.t(this, "qr_cam_perm_needed"), Toast.LENGTH_SHORT).show();
                ActivityCompat.requestPermissions(this,
                        new String[]{Manifest.permission.CAMERA}, REQ_REQUEST_CAMERA);
            }
        }
    }

    // ==================================================================
    // WEBSITE-HEADER + SLIDE-OUT SIDEBAR PRO SUPER-APP UI (SONU AI v2.5.5)
    // ==================================================================
    private void buildFiveTabSuperAppUI() {
        if (chatHistoryView != null) {
            savedChatLog = chatHistoryView.getText().toString();
        }
        lastQuickActionsSig = "";
        sidebarOpen = false;

        FrameLayout rootFrame = new FrameLayout(this);
        rootFrame.setBackgroundColor(Color.parseColor("#120C16"));

        LinearLayout master = new LinearLayout(this);
        master.setOrientation(LinearLayout.VERTICAL);
        master.setBackgroundColor(Color.parseColor("#120C16"));

        // 1. Unique Signature Dark-Rose Luxury Header (v2.5.8 — Glowing Crown + Halo Medallion + Glass Capsules)
        View headerCrownGlow = new View(this);
        GradientDrawable crownGrad = new GradientDrawable(
                GradientDrawable.Orientation.LEFT_RIGHT,
                new int[]{Color.parseColor("#DB2777"), Color.parseColor("#F472B6"), Color.parseColor("#38BDF8")});
        headerCrownGlow.setBackground(crownGrad);
        master.addView(headerCrownGlow, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, dp(2)));

        LinearLayout topWebHeader = new LinearLayout(this);
        topWebHeader.setOrientation(LinearLayout.VERTICAL);
        topWebHeader.setGravity(Gravity.CENTER_HORIZONTAL);
        GradientDrawable hdrGrad = new GradientDrawable(
                GradientDrawable.Orientation.TL_BR,
                new int[]{Color.parseColor("#261539"), Color.parseColor("#1C1224"), Color.parseColor("#140C1D")});
        float bRad = dp(22);
        hdrGrad.setCornerRadii(new float[]{0f, 0f, 0f, 0f, bRad, bRad, bRad, bRad});
        hdrGrad.setStroke(dp(1), Color.parseColor("#3B204A"));
        topWebHeader.setBackground(hdrGrad);
        topWebHeader.setPadding(dp(8), dp(9), dp(8), dp(11));

        FrameLayout topBarRow = new FrameLayout(this);
        topBarRow.setLayoutParams(new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT));

        // FAR-LEFT: Slightly Larger Stylish Sidebar Menu Button (☰)
        btnMenuThreeDot = new Button(this);
        btnMenuThreeDot.setText("☰");
        btnMenuThreeDot.setAllCaps(false);
        btnMenuThreeDot.setTextColor(Color.parseColor("#FBCFE8"));
        btnMenuThreeDot.setTextSize(19.5f);
        btnMenuThreeDot.setTypeface(Typeface.DEFAULT_BOLD);
        btnMenuThreeDot.setMinimumWidth(0);
        btnMenuThreeDot.setMinimumHeight(0);
        btnMenuThreeDot.setMinWidth(0);
        btnMenuThreeDot.setMinHeight(0);
        btnMenuThreeDot.setPadding(dp(12), dp(6), dp(12), dp(6));
        GradientDrawable menuBg = new GradientDrawable(
                GradientDrawable.Orientation.TL_BR,
                new int[]{Color.parseColor("#361E4E"), Color.parseColor("#221334")});
        menuBg.setCornerRadius(dp(14));
        menuBg.setStroke(dp(1), Color.parseColor("#F472B6"));
        btnMenuThreeDot.setBackground(menuBg);
        btnMenuThreeDot.setOnClickListener(v -> {
            vibrateGentle();
            toggleSidebarDrawer();
        });
        FrameLayout.LayoutParams menuLp = new FrameLayout.LayoutParams(
                dp(46), dp(42), Gravity.START | Gravity.CENTER_VERTICAL);
        topBarRow.addView(btnMenuThreeDot, menuLp);

        // CENTER: Glowing Rose-Aurora Halo Medallion framing 86dp UHD Sonu Live Avatar
        FrameLayout avatarHaloFrame = new FrameLayout(this);
        GradientDrawable haloBg = new GradientDrawable();
        haloBg.setShape(GradientDrawable.OVAL);
        haloBg.setColors(new int[]{Color.parseColor("#3B204A"), Color.parseColor("#1B1326")});
        haloBg.setStroke(dp(1), Color.parseColor("#F472B6"));
        avatarHaloFrame.setBackground(haloBg);

        avatarView = new SonuLiveAvatarView(this);
        FrameLayout.LayoutParams avLp = new FrameLayout.LayoutParams(dp(86), dp(86), Gravity.CENTER);
        avatarHaloFrame.addView(avatarView, avLp);

        FrameLayout.LayoutParams haloLp = new FrameLayout.LayoutParams(dp(96), dp(96), Gravity.CENTER);
        topBarRow.addView(avatarHaloFrame, haloLp);

        // FAR-RIGHT: Larger Master ON / OFF Pill pushed cleanly to the right edge
        btnMasterPower = new Button(this);
        btnMasterPower.setAllCaps(false);
        btnMasterPower.setTextSize(11.8f);
        btnMasterPower.setTypeface(Typeface.DEFAULT_BOLD);
        btnMasterPower.setMinimumWidth(0);
        btnMasterPower.setMinimumHeight(0);
        btnMasterPower.setMinWidth(0);
        btnMasterPower.setMinHeight(0);
        btnMasterPower.setPadding(dp(14), dp(8), dp(14), dp(8));
        btnMasterPower.setOnClickListener(v -> toggleMasterAgentPower());
        FrameLayout.LayoutParams pwrLp = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT, FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.END | Gravity.CENTER_VERTICAL);
        topBarRow.addView(btnMasterPower, pwrLp);

        topWebHeader.addView(topBarRow);

        // CENTERED SIGNATURE BRAND TITLE WITH SUBTLE ROSE GLOW
        TextView appTitle = new TextView(this);
        appTitle.setText("✦ " + AppStrings.t(this, "app_title") + " ✦");
        appTitle.setTextColor(Color.parseColor("#FDF2F8"));
        appTitle.setTextSize(19.5f);
        appTitle.setTypeface(Typeface.DEFAULT_BOLD);
        appTitle.setLetterSpacing(0.08f);
        appTitle.setShadowLayer(10f, 0f, 2f, Color.parseColor("#DB2777"));
        appTitle.setGravity(Gravity.CENTER);
        appTitle.setPadding(0, dp(4), 0, dp(3));
        topWebHeader.addView(appTitle, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT));

        // Sleek Glass Status Capsule
        statusLabel = new TextView(this);
        statusLabel.setText(AppStrings.t(this, "status_searching"));
        statusLabel.setTextColor(Color.parseColor("#FBCFE8"));
        statusLabel.setTextSize(11.2f);
        statusLabel.setTypeface(Typeface.DEFAULT_BOLD);
        statusLabel.setGravity(Gravity.CENTER);
        statusLabel.setSingleLine(true);
        statusLabel.setEllipsize(TextUtils.TruncateAt.END);
        statusLabel.setPadding(dp(12), dp(4), dp(12), dp(4));
        GradientDrawable statusCapsule = new GradientDrawable();
        statusCapsule.setColor(Color.parseColor("#231434"));
        statusCapsule.setCornerRadius(dp(99));
        statusCapsule.setStroke(dp(1), Color.parseColor("#3B204A"));
        statusLabel.setBackground(statusCapsule);
        LinearLayout.LayoutParams stCapLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        stCapLp.bottomMargin = dp(5);
        topWebHeader.addView(statusLabel, stCapLp);

        // Twin Stylish Telemetry & Audio Badges Row
        LinearLayout metaBadgesRow = new LinearLayout(this);
        metaBadgesRow.setOrientation(LinearLayout.HORIZONTAL);
        metaBadgesRow.setGravity(Gravity.CENTER);
        metaBadgesRow.setLayoutParams(new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT));

        pcHealthLabel = new TextView(this);
        pcHealthLabel.setText("🔒 SonuLink v4");
        pcHealthLabel.setTextColor(Color.parseColor("#CBD5E1"));
        pcHealthLabel.setTextSize(10.3f);
        pcHealthLabel.setGravity(Gravity.CENTER);
        pcHealthLabel.setSingleLine(true);
        pcHealthLabel.setEllipsize(TextUtils.TruncateAt.END);
        pcHealthLabel.setPadding(dp(9), dp(3), dp(9), dp(3));
        GradientDrawable hBadgeBg = new GradientDrawable();
        hBadgeBg.setColor(Color.parseColor("#1B1326"));
        hBadgeBg.setCornerRadius(dp(99));
        hBadgeBg.setStroke(dp(1), Color.parseColor("#3B204A"));
        pcHealthLabel.setBackground(hBadgeBg);
        LinearLayout.LayoutParams hBadgeLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        hBadgeLp.rightMargin = dp(6);
        metaBadgesRow.addView(pcHealthLabel, hBadgeLp);

        routeLabel = new TextView(this);
        routeLabel.setText("🎧 " + AppStrings.t(this, "audio_phone_speaker"));
        routeLabel.setTextColor(Color.parseColor("#38BDF8"));
        routeLabel.setTextSize(10.3f);
        routeLabel.setGravity(Gravity.CENTER);
        routeLabel.setSingleLine(true);
        routeLabel.setEllipsize(TextUtils.TruncateAt.END);
        routeLabel.setPadding(dp(9), dp(3), dp(9), dp(3));
        GradientDrawable rBadgeBg = new GradientDrawable();
        rBadgeBg.setColor(Color.parseColor("#1B1326"));
        rBadgeBg.setCornerRadius(dp(99));
        rBadgeBg.setStroke(dp(1), Color.parseColor("#38BDF8"));
        routeLabel.setBackground(rBadgeBg);
        metaBadgesRow.addView(routeLabel, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT));

        topWebHeader.addView(metaBadgesRow);

        activeTaskPillView = new TextView(this);
        activeTaskPillView.setTextColor(Color.parseColor("#F9A8D4"));
        activeTaskPillView.setTextSize(11.4f);
        activeTaskPillView.setTypeface(Typeface.DEFAULT_BOLD);
        activeTaskPillView.setPadding(dp(11), dp(5), dp(11), dp(5));
        GradientDrawable pillBg = new GradientDrawable();
        pillBg.setColor(Color.parseColor("#2B1838"));
        pillBg.setCornerRadius(dp(99));
        pillBg.setStroke(dp(1), Color.parseColor("#F472B6"));
        activeTaskPillView.setBackground(pillBg);
        LinearLayout.LayoutParams pillLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        pillLp.topMargin = dp(6);
        activeTaskPillView.setLayoutParams(pillLp);
        activeTaskPillView.setVisibility(View.GONE);
        activeTaskPillView.setOnClickListener(v -> {
            vibrateGentle();
            SonuBridgeService s = SonuBridgeService.INSTANCE;
            if (s != null) {
                s.stopActivePcTasksAsync();
                activeTaskPillView.setVisibility(View.GONE);
            }
        });
        topWebHeader.addView(activeTaskPillView);

        LinearLayout.LayoutParams hdrWrapLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        hdrWrapLp.setMargins(dp(4), 0, dp(4), dp(2));
        master.addView(topWebHeader, hdrWrapLp);

        // Master OFF Standby Banner (visible only when Master Power is OFF)
        standbyBanner = new TextView(this);
        standbyBanner.setText(AppStrings.t(this, "agent_off_banner"));
        standbyBanner.setTextColor(Color.parseColor("#FECACA"));
        standbyBanner.setTextSize(12f);
        standbyBanner.setPadding(dp(14), dp(9), dp(14), dp(9));
        GradientDrawable sbBg = new GradientDrawable();
        sbBg.setColor(Color.parseColor("#3B121D"));
        sbBg.setCornerRadius(dp(12));
        sbBg.setStroke(dp(1), Color.parseColor("#EF4444"));
        standbyBanner.setBackground(sbBg);
        LinearLayout.LayoutParams sbLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        sbLp.setMargins(dp(12), dp(8), dp(12), dp(4));
        standbyBanner.setLayoutParams(sbLp);
        standbyBanner.setVisibility(AppStrings.isAgentMasterOn(this) ? View.GONE : View.VISIBLE);
        master.addView(standbyBanner);

        // 2. Full-Height Section Page Container (NO Bottom Navigation Bar!)
        pageContainer = new FrameLayout(this);
        pageContainer.setLayoutParams(new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f));
        pageContainer.setPadding(0, dp(6), 0, 0);

        tabPages[0] = buildTabLiveVoiceAndChat();
        tabPages[1] = buildTabQrAndVision();
        tabPages[2] = buildTabTouchAndAppControl();
        tabPages[3] = buildTabPcRemoteTrackpad();
        tabPages[4] = buildTabFileAndClipboardDrop();
        tabPages[5] = buildTabProCustomizeAndShield();

        for (int i = 0; i < TOTAL_SECTIONS; i++) {
            pageContainer.addView(tabPages[i], new FrameLayout.LayoutParams(
                    FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        }
        master.addView(pageContainer);

        rootFrame.addView(master, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));

        // 3. Slide-Out Website Sidebar Navigation Drawer Overlay (Opened via ⋮ button)
        sidebarOverlay = new FrameLayout(this);
        sidebarOverlay.setVisibility(View.GONE);

        sidebarScrim = new View(this);
        sidebarScrim.setBackgroundColor(Color.parseColor("#B009060E"));
        sidebarScrim.setOnClickListener(v -> closeSidebarDrawer());
        sidebarOverlay.addView(sidebarScrim, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));

        sidebarPanel = new LinearLayout(this);
        sidebarPanel.setOrientation(LinearLayout.VERTICAL);
        sidebarPanel.setClickable(true);
        sidebarPanel.setPadding(dp(16), dp(18), dp(16), dp(20));
        GradientDrawable drawerBg = new GradientDrawable();
        drawerBg.setColor(Color.parseColor("#181024"));
        drawerBg.setStroke(dp(1), Color.parseColor("#3B204A"));
        sidebarPanel.setBackground(drawerBg);

        // Sidebar Brand Header
        LinearLayout sbHdr = new LinearLayout(this);
        sbHdr.setOrientation(LinearLayout.HORIZONTAL);
        sbHdr.setGravity(Gravity.CENTER_VERTICAL);
        sbHdr.setPadding(dp(4), 0, dp(2), dp(14));

        SonuLiveAvatarView miniLogo = new SonuLiveAvatarView(this);
        miniLogo.setLiveState(true, false, true);
        LinearLayout.LayoutParams mlLp = new LinearLayout.LayoutParams(dp(38), dp(38));
        mlLp.rightMargin = dp(10);
        sbHdr.addView(miniLogo, mlLp);

        LinearLayout sbBrandCol = new LinearLayout(this);
        sbBrandCol.setOrientation(LinearLayout.VERTICAL);
        sbBrandCol.setLayoutParams(new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));

        TextView sbTitle = new TextView(this);
        sbTitle.setText(AppStrings.t(this, "sidebar_title"));
        sbTitle.setTextColor(Color.parseColor("#FDF2F8"));
        sbTitle.setTextSize(16.5f);
        sbTitle.setTypeface(Typeface.DEFAULT_BOLD);
        sbBrandCol.addView(sbTitle);

        TextView sbSub = new TextView(this);
        sbSub.setText(AppStrings.t(this, "sidebar_sub"));
        sbSub.setTextColor(Color.parseColor("#F472B6"));
        sbSub.setTextSize(10.8f);
        sbBrandCol.addView(sbSub);

        sbHdr.addView(sbBrandCol);

        Button btnCloseDrawer = new Button(this);
        btnCloseDrawer.setText("✕");
        btnCloseDrawer.setAllCaps(false);
        btnCloseDrawer.setTextColor(Color.parseColor("#CBD5E1"));
        btnCloseDrawer.setTextSize(14f);
        btnCloseDrawer.setMinimumWidth(0);
        btnCloseDrawer.setMinimumHeight(0);
        btnCloseDrawer.setPadding(dp(10), dp(6), dp(10), dp(6));
        GradientDrawable xBg = new GradientDrawable();
        xBg.setColor(Color.parseColor("#271B36"));
        xBg.setCornerRadius(dp(10));
        btnCloseDrawer.setBackground(xBg);
        btnCloseDrawer.setOnClickListener(v -> closeSidebarDrawer());
        sbHdr.addView(btnCloseDrawer);

        sidebarPanel.addView(sbHdr);

        View sbDiv = new View(this);
        sbDiv.setBackgroundColor(Color.parseColor("#312046"));
        LinearLayout.LayoutParams divLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, dp(1));
        divLp.bottomMargin = dp(12);
        sidebarPanel.addView(sbDiv, divLp);

        ScrollView navScroll = new ScrollView(this);
        LinearLayout navList = new LinearLayout(this);
        navList.setOrientation(LinearLayout.VERTICAL);

        String[] navKeys = {
                "nav_live",
                "nav_vision",
                "nav_touch",
                "nav_remote",
                "nav_files",
                "nav_customize"
        };
        for (int i = 0; i < TOTAL_SECTIONS; i++) {
            final int idx = i;
            Button nb = new Button(this);
            nb.setText(AppStrings.t(this, navKeys[i]));
            nb.setAllCaps(false);
            nb.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
            nb.setTextSize(13.2f);
            nb.setMinimumHeight(dp(44));
            nb.setMinHeight(dp(44));
            nb.setPadding(dp(14), dp(11), dp(14), dp(11));
            nb.setOnClickListener(v -> {
                vibrateGentle();
                selectTab(idx);
                closeSidebarDrawer();
            });
            navButtons[i] = nb;
            LinearLayout.LayoutParams itemLp = new LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
            itemLp.bottomMargin = dp(6);
            navList.addView(nb, itemLp);
        }
        navScroll.addView(navList);
        sidebarPanel.addView(navScroll, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f));

        // Compact Re-Sync Connection Button in Left Sidebar
        btnSyncHeader = makeActionButton("🔄 " + AppStrings.t(this, "sync_toast"), "#261738", v -> {
            closeSidebarDrawer();
            if (!ensureAgentMasterActive()) return;
            vibrateGentle();
            SonuBridgeService s = SonuBridgeService.INSTANCE;
            if (s != null) {
                s.triggerImmediateReconnect();
            } else {
                startBridgeService(null, null);
            }
            Toast.makeText(this, AppStrings.t(this, "sync_toast"), Toast.LENGTH_SHORT).show();
        });
        LinearLayout.LayoutParams syncSbLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        syncSbLp.topMargin = dp(6);
        sidebarPanel.addView(btnSyncHeader, syncSbLp);

        Button btnSidebarDisconnect = new Button(this);
        btnSidebarDisconnect.setText(getDisconnectMenuLabel());
        btnSidebarDisconnect.setAllCaps(false);
        btnSidebarDisconnect.setTextColor(Color.parseColor("#FEF2F2"));
        btnSidebarDisconnect.setTextSize(11.8f);
        btnSidebarDisconnect.setTypeface(Typeface.DEFAULT_BOLD);
        btnSidebarDisconnect.setMinimumHeight(0);
        btnSidebarDisconnect.setMinHeight(0);
        btnSidebarDisconnect.setPadding(dp(11), dp(9), dp(11), dp(9));
        GradientDrawable discBg = new GradientDrawable();
        discBg.setColor(Color.parseColor("#4C1D24"));
        discBg.setCornerRadius(dp(11));
        discBg.setStroke(dp(1), Color.parseColor("#F87171"));
        btnSidebarDisconnect.setBackground(discBg);
        btnSidebarDisconnect.setOnClickListener(v -> {
            vibrateGentle();
            closeSidebarDrawer();
            showQrDisconnectSecurityDialog();
        });
        LinearLayout.LayoutParams discLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        discLp.topMargin = dp(7);
        sidebarPanel.addView(btnSidebarDisconnect, discLp);

        TextView sbFooter = new TextView(this);
        sbFooter.setText("✦ SONU AI v" + BuildConfig.SONUAI_VERSION + " · Play-Protect Verified Assistant");
        sbFooter.setTextColor(Color.parseColor("#64748B"));
        sbFooter.setTextSize(10.2f);
        sbFooter.setPadding(dp(4), dp(8), dp(4), 0);
        sidebarPanel.addView(sbFooter);

        int drawerWidthPx = Math.min(dp(278), Math.round(getResources().getDisplayMetrics().widthPixels * 0.78f));
        // STRICT LEFT-SIDE SIDEBAR DRAWER (Gravity.START — Never on the Right!)
        FrameLayout.LayoutParams drawerLp = new FrameLayout.LayoutParams(
                drawerWidthPx, FrameLayout.LayoutParams.MATCH_PARENT, Gravity.START);
        sidebarOverlay.addView(sidebarPanel, drawerLp);

        rootFrame.addView(sidebarOverlay, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));

        setContentView(rootFrame);
        if (activeTab < 0 || activeTab >= TOTAL_SECTIONS) activeTab = 0;
        selectTab(activeTab);
        applyMasterPowerVisuals();
        refreshUiState();
    }

    private void toggleSidebarDrawer() {
        if (sidebarOpen) {
            closeSidebarDrawer();
        } else {
            openSidebarDrawer();
        }
    }

    private void openSidebarDrawer() {
        if (sidebarOverlay == null || sidebarPanel == null) return;
        sidebarOpen = true;
        sidebarOverlay.setVisibility(View.VISIBLE);
        sidebarScrim.setAlpha(0f);
        sidebarScrim.animate().alpha(1f).setDuration(180).start();
        float w = Math.max(dp(270), sidebarPanel.getWidth());
        sidebarPanel.setTranslationX(-w);
        ObjectAnimator.ofFloat(sidebarPanel, "translationX", -w, 0f).setDuration(195).start();
    }

    private void closeSidebarDrawer() {
        if (!sidebarOpen || sidebarOverlay == null || sidebarPanel == null) return;
        sidebarOpen = false;
        float w = Math.max(dp(270), sidebarPanel.getWidth());
        sidebarScrim.animate().alpha(0f).setDuration(155).start();
        ObjectAnimator anim = ObjectAnimator.ofFloat(sidebarPanel, "translationX", 0f, -w);
        anim.setDuration(165);
        anim.start();
        uiHandler.postDelayed(() -> {
            if (!sidebarOpen && sidebarOverlay != null) {
                sidebarOverlay.setVisibility(View.GONE);
            }
        }, 170);
    }

    private void toggleMasterAgentPower() {
        vibrateGentle();
        boolean nextOn = !AppStrings.isAgentMasterOn(this);
        AppStrings.setAgentMasterOn(this, nextOn);
        if (nextOn) {
            startBridgeService(null, null);
            SonuBridgeService s = SonuBridgeService.INSTANCE;
            if (s != null) s.setAgentMasterEnabled(true);
            Toast.makeText(this, AppStrings.t(this, "agent_turned_on"), Toast.LENGTH_SHORT).show();
        } else {
            pcLiveScreenEnabled = false;
            updatePcLiveScreenToggleVisuals();
            SonuBridgeService s = SonuBridgeService.INSTANCE;
            if (s != null) {
                s.setAgentMasterEnabled(false);
            } else {
                Intent stopIn = new Intent(this, SonuBridgeService.class);
                stopIn.setAction("STOP_MASTER");
                stopService(stopIn);
            }
            Toast.makeText(this, AppStrings.t(this, "agent_turned_off"), Toast.LENGTH_SHORT).show();
        }
        applyMasterPowerVisuals();
        refreshUiState();
    }

    private void applyMasterPowerVisuals() {
        boolean masterOn = AppStrings.isAgentMasterOn(this);
        if (btnMasterPower != null) {
            btnMasterPower.setText(AppStrings.t(this, masterOn ? "power_on" : "power_off"));
            btnMasterPower.setTextColor(Color.WHITE);
            GradientDrawable pBg = new GradientDrawable(
                    GradientDrawable.Orientation.TL_BR,
                    masterOn
                            ? new int[]{Color.parseColor("#059669"), Color.parseColor("#047857")}
                            : new int[]{Color.parseColor("#881337"), Color.parseColor("#4C0519")});
            pBg.setCornerRadius(dp(99));
            pBg.setStroke(dp(1), Color.parseColor(masterOn ? "#6EE7B7" : "#FCA5A5"));
            btnMasterPower.setBackground(pBg);
        }
        if (standbyBanner != null) {
            standbyBanner.setVisibility(masterOn ? View.GONE : View.VISIBLE);
        }
        if (pageContainer != null) {
            // Keep Customize & Touch Setup tabs crisp even while Master OFF
            pageContainer.setAlpha((masterOn || activeTab == 2 || activeTab == 5) ? 1.0f : 0.55f);
        }
    }

    private void selectTab(int idx) {
        if (idx < 0 || idx >= TOTAL_SECTIONS) idx = 0;
        activeTab = idx;
        for (int i = 0; i < TOTAL_SECTIONS; i++) {
            if (tabPages[i] != null) {
                tabPages[i].setVisibility(i == idx ? View.VISIBLE : View.GONE);
            }
            if (navButtons[i] != null) {
                GradientDrawable bg = new GradientDrawable();
                bg.setCornerRadius(dp(12));
                if (i == idx) {
                    bg.setColor(Color.parseColor("#3B1936"));
                    bg.setStroke(dp(1), Color.parseColor("#F472B6"));
                    navButtons[i].setTextColor(Color.parseColor("#FCE7F3"));
                    navButtons[i].setTypeface(Typeface.DEFAULT_BOLD);
                } else {
                    bg.setColor(Color.parseColor("#211630"));
                    bg.setStroke(dp(1), Color.parseColor("#2E1D42"));
                    navButtons[i].setTextColor(Color.parseColor("#CBD5E1"));
                    navButtons[i].setTypeface(Typeface.DEFAULT);
                }
                navButtons[i].setBackground(bg);
            }
        }
        applyMasterPowerVisuals();
    }

    // ---------------- SECTION 2: FULL MOBILE SYSTEM ASSISTANT, 29-APP HUB & TOUCH ----------------
    private static final String[][] ALL_29_FLAGSHIP_APPS = new String[][]{
            {"🎵 TikTok", "com.zhiliaoapp.musically", "https://www.tiktok.com"},
            {"▶ YouTube", "com.google.android.youtube", "https://m.youtube.com"},
            {"💬 WhatsApp", "com.whatsapp", "https://wa.me"},
            {"📘 Facebook", "com.facebook.katana", "https://m.facebook.com"},
            {"⚡ Messenger", "com.facebook.orca", "https://www.messenger.com"},
            {"📸 Instagram", "com.instagram.android", "https://www.instagram.com"},
            {"🧵 Threads", "com.instagram.barcelona", "https://www.threads.net"},
            {"✈ Telegram", "org.telegram.messenger", "https://web.telegram.org"},
            {"𝕏 X (Twitter)", "com.twitter.android", "https://x.com"},
            {"🎮 Discord", "com.discord", "https://discord.com/app"},
            {"💼 LinkedIn", "com.linkedin.android", "https://www.linkedin.com"},
            {"🌐 Chrome", "com.android.chrome", "https://www.google.com"},
            {"✉ Gmail", "com.google.android.gm", "https://mail.google.com"},
            {"🗺 Google Maps", "com.google.android.apps.maps", "https://maps.google.com"},
            {"🎬 CapCut", "com.lemon.lvoverseas", "https://www.capcut.com"},
            {"📷 Camera", "android.media.action.IMAGE_CAPTURE", ""},
            {"🖼 Gallery", "__gallery__", ""},
            {"📁 Files", "com.google.android.apps.nbu.files", ""},
            {"⚙ Settings", "android.settings.SETTINGS", ""},
            {"🏠 Google Home", "com.google.android.apps.chromecast.app", "https://home.google.com"},
            {"⏰ Clock", "com.google.android.deskclock", ""},
            {"🟢 Fiverr", "com.fiverr.fiverr", "https://www.fiverr.com"},
            {"📅 Calendar", "com.google.android.calendar", "https://calendar.google.com"},
            {"📞 Phone", "android.intent.action.DIAL", "tel:"},
            {"🛍 Play Store", "com.android.vending", "https://play.google.com"},
            {"☁ Drive", "com.google.android.apps.docs", "https://drive.google.com"},
            {"👤 Contacts", "com.google.android.contacts", ""},
            {"🎧 Music", "com.google.android.apps.youtube.music", "https://music.youtube.com"},
            {"🟢 Spotify", "com.spotify.music", "https://open.spotify.com"}
    };

    private View buildTabTouchAndAppControl() {
        ScrollView sv = new ScrollView(this);
        LinearLayout col = makePageColumn();

        // Card 0: SONU Full Mobile System Assistant (Play-Protect EFP-Clean Background Launch + Wireless ADB + App Sync)
        LinearLayout assCard = makeCard("#1B1326", "#F472B6");
        assCard.addView(makeSectionTitle("🛡️ Full Mobile System Assistant"));

        assistantSetupBadge = new TextView(this);
        assistantSetupBadge.setTextSize(11.4f);
        assistantSetupBadge.setPadding(0, 0, 0, dp(8));
        assistantSetupBadge.setTextColor(Color.parseColor("#6EE7B7"));
        assistantSetupBadge.setText("✅ Play-Protect Verified · Instant 29-App Launch, Zero Audio/Call Interference & PC App Memory Sync ready!");
        assCard.addView(assistantSetupBadge);

        LinearLayout permRow = new LinearLayout(this);
        permRow.setOrientation(LinearLayout.HORIZONTAL);
        Button btnEnableBg = makeActionButton("⚡ 1. Unrestricted Battery", "#BE185D", v -> {
            vibrateGentle();
            try {
                Intent info = new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS);
                info.setData(Uri.fromParts("package", getPackageName(), null));
                startActivity(info);
            } catch (Exception ignored) {}
        });
        btnOverlayPerm = makeActionButton("🔧 2. Wireless Debugging", "#4C1D95", v -> {
            vibrateGentle();
            try {
                Intent in = new Intent(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS);
                in.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(in);
            } catch (Exception ignored) {
                try {
                    Intent info = new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS);
                    info.setData(Uri.fromParts("package", getPackageName(), null));
                    startActivity(info);
                } catch (Exception ignored2) {}
            }
        });
        addTwoButtons(permRow, btnEnableBg, btnOverlayPerm);
        assCard.addView(permRow);

        paymentGuardStatusView = new TextView(this);
        paymentGuardStatusView.setTextSize(11.5f);
        paymentGuardStatusView.setPadding(0, dp(6), 0, dp(4));
        refreshPaymentGuardStatus();
        assCard.addView(paymentGuardStatusView);

        Button btnUsageAccess = makeActionButton("🛡 Configure Foreground Payment-App Guard", "#1E293B", v -> {
            vibrateGentle();
            try {
                startActivity(new Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS));
            } catch (Exception e) {
                Toast.makeText(this, "Could not open Usage Access settings.", Toast.LENGTH_LONG).show();
            }
        });
        LinearLayout.LayoutParams guardLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        guardLp.topMargin = dp(5);
        assCard.addView(btnUsageAccess, guardLp);

        Button btnSyncApps = makeActionButton("🔄 Sync Eligible Installed Apps (Payment Apps Excluded)", "#1E293B", v -> {
            vibrateGentle();
            SonuBridgeService s = SonuBridgeService.INSTANCE;
            if (s != null) {
                s.syncInstalledAppsToDesktopAsync(true);
                Toast.makeText(this, "Syncing eligible apps. Payment and financial apps are filtered on the phone and PC.", Toast.LENGTH_LONG).show();
            }
        });
        LinearLayout.LayoutParams syncLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        syncLp.topMargin = dp(7);
        assCard.addView(btnSyncApps, syncLp);
        col.addView(assCard);

        // Card 1: Phone Volume, Non-Intrusive Media Controls & Complete 29-App Smart Hub
        LinearLayout card = makeCard("#1B1326", "#10B981");
        card.addView(makeSectionTitle("📱 Volume, Media & All 29 Flagship Apps"));

        LinearLayout volRow = new LinearLayout(this);
        volRow.setOrientation(LinearLayout.HORIZONTAL);
        Button bVolDn = makeActionButton("🔉 Vol -", "#271B36", v -> adjustLocalPhoneVolume(-1));
        Button bVolUp = makeActionButton("🔊 Vol +", "#271B36", v -> adjustLocalPhoneVolume(1));
        Button bVolMute = makeActionButton("🔇 Mute", "#271B36", v -> adjustLocalPhoneVolume(0));
        addThreeButtons(volRow, bVolDn, bVolUp, bVolMute);
        card.addView(volRow);

        LinearLayout medRow = new LinearLayout(this);
        medRow.setOrientation(LinearLayout.HORIZONTAL);
        medRow.setPadding(0, dp(6), 0, 0);
        Button bPrev = makeActionButton("⏮ Prev", "#271B36", v -> dispatchLocalMediaKey(KeyEvent.KEYCODE_MEDIA_PREVIOUS));
        Button bPlayPause = makeActionButton("⏯ Play/Pause", "#271B36", v -> dispatchLocalMediaKey(KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE));
        Button bNext = makeActionButton("⏭ Next", "#271B36", v -> dispatchLocalMediaKey(KeyEvent.KEYCODE_MEDIA_NEXT));
        addThreeButtons(medRow, bPrev, bPlayPause, bNext);
        card.addView(medRow);

        EditText appSearchIn = makeInput("🔍 Filter all 29 apps (TikTok, WhatsApp, Fiverr, Maps, Music...)");
        LinearLayout.LayoutParams srchLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        srchLp.topMargin = dp(8);
        card.addView(appSearchIn, srchLp);

        appsGridContainer = new LinearLayout(this);
        appsGridContainer.setOrientation(LinearLayout.VERTICAL);
        appsGridContainer.setPadding(0, dp(6), 0, 0);
        card.addView(appsGridContainer);
        populate29AppsGrid("");

        appSearchIn.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {
                populate29AppsGrid(s == null ? "" : s.toString());
            }
            @Override public void afterTextChanged(Editable s) {}
        });
        col.addView(card);

        // Card 2: Wireless Scroll & Touch Engine (100% Play-Protect Clean via Wireless Debugging)
        LinearLayout adbCard = makeCard("#1B1326", "#38BDF8");
        adbCard.addView(makeSectionTitle("⚡ Eligible App Scroll & Touch (Payment Apps Blocked)"));

        adbStatusTextView = new TextView(this);
        adbStatusTextView.setText("ℹ️ Pair Wireless Debugging for eligible apps. Payment and financial apps are blocked from discovery and remote screen control.");
        adbStatusTextView.setTextColor(Color.parseColor("#CBD5E1"));
        adbStatusTextView.setTextSize(11.2f);
        adbStatusTextView.setPadding(0, 0, 0, dp(8));
        adbCard.addView(adbStatusTextView);

        Button btnOpenDev = makeActionButton("⚙ 1. Open Wireless Debugging Settings", "#1E293B", v -> {
            vibrateGentle();
            try {
                Intent dev = new Intent(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS);
                dev.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(dev);
            } catch (Exception e) {
                try {
                    Intent st = new Intent(Settings.ACTION_SETTINGS);
                    st.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    startActivity(st);
                } catch (Exception ignored) {}
            }
        });
        adbCard.addView(btnOpenDev);

        LinearLayout pairInputsRow = new LinearLayout(this);
        pairInputsRow.setOrientation(LinearLayout.HORIZONTAL);
        pairInputsRow.setPadding(0, dp(7), 0, 0);
        final EditText inPairPort = makeInput("Pair Port (e.g. 39421)");
        final EditText inPairCode = makeInput("6-Digit Code");
        LinearLayout.LayoutParams ip1 = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        ip1.rightMargin = dp(6);
        LinearLayout.LayoutParams ip2 = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        pairInputsRow.addView(inPairPort, ip1);
        pairInputsRow.addView(inPairCode, ip2);
        adbCard.addView(pairInputsRow);

        final EditText inConnectPort = makeInput("Main Wireless Port (optional, e.g. 41555)");
        LinearLayout.LayoutParams cpLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        cpLp.topMargin = dp(6);
        adbCard.addView(inConnectPort, cpLp);

        Button btnPairAdb = makeActionButton("⚡ 2. Pair Full Scroll & Touch", "#0284C7", v -> {
            if (!ensureAgentMasterActive()) return;
            vibrateGentle();
            final String pPort = inPairPort.getText().toString().trim();
            final String pCode = inPairCode.getText().toString().trim();
            final String cPort = inConnectPort.getText().toString().trim();
            if (adbStatusTextView != null) {
                adbStatusTextView.setText("⏳ Connecting Wireless Scroll & Touch from PC...");
                adbStatusTextView.setTextColor(Color.parseColor("#FDE68A"));
            }
            new Thread(() -> {
                try {
                    SonuBridgeService s = SonuBridgeService.INSTANCE;
                    if (s == null || !s.connected) {
                        uiHandler.post(() -> {
                            if (adbStatusTextView != null) {
                                adbStatusTextView.setText("⚠️ Connect phone to PC first.");
                                adbStatusTextView.setTextColor(Color.parseColor("#FCA5A5"));
                            }
                        });
                        return;
                    }
                    JSONObject body = new JSONObject();
                    if (!pPort.isEmpty()) body.put("pair_port", Integer.parseInt(pPort.replaceAll("[^0-9]", "")));
                    if (!pCode.isEmpty()) body.put("pair_code", pCode);
                    if (!cPort.isEmpty()) body.put("connect_port", Integer.parseInt(cPort.replaceAll("[^0-9]", "")));
                    JSONObject res = s.httpPostJson("/api/mobile/adb_pair", body);
                    final boolean ok = res != null && res.optBoolean("ok", false);
                    final String msg = res != null ? res.optString("message", ok ? "Paired!" : "Failed") : "PC unreachable";
                    uiHandler.post(() -> {
                        if (adbStatusTextView != null) {
                            adbStatusTextView.setText((ok ? "✅ " : "⚠️ ") + msg);
                            adbStatusTextView.setTextColor(Color.parseColor(ok ? "#6EE7B7" : "#FCA5A5"));
                        }
                    });
                } catch (Exception ex) {
                    uiHandler.post(() -> {
                        if (adbStatusTextView != null) {
                            adbStatusTextView.setText("⚠️ Check port/code numbers and try again.");
                            adbStatusTextView.setTextColor(Color.parseColor("#FCA5A5"));
                        }
                    });
                }
            }).start();
        });
        LinearLayout.LayoutParams bpLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        bpLp.topMargin = dp(7);
        adbCard.addView(btnPairAdb, bpLp);
        col.addView(adbCard);

        refreshAdbStatusAsync();

        sv.addView(col);
        return sv;
    }

    private void adjustLocalPhoneVolume(int dir) {
        vibrateGentle();
        try {
            AudioManager am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
            if (am == null) return;
            if (dir == 0) {
                am.adjustStreamVolume(AudioManager.STREAM_MUSIC, AudioManager.ADJUST_TOGGLE_MUTE, AudioManager.FLAG_SHOW_UI);
            } else if (dir > 0) {
                am.adjustStreamVolume(AudioManager.STREAM_MUSIC, AudioManager.ADJUST_RAISE, AudioManager.FLAG_SHOW_UI);
            } else {
                am.adjustStreamVolume(AudioManager.STREAM_MUSIC, AudioManager.ADJUST_LOWER, AudioManager.FLAG_SHOW_UI);
            }
        } catch (Exception ignored) {}
    }

    private void openNativePhoneGallery() {
        vibrateGentle();
        String[] pkgs = new String[]{
                "com.coloros.gallery3d",
                "com.oplus.gallery",
                "com.google.android.apps.photos",
                "com.sec.android.gallery3d",
                "com.miui.gallery"
        };
        for (String p : pkgs) {
            try {
                Intent li = getPackageManager().getLaunchIntentForPackage(p);
                if (li != null) {
                    li.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    startActivity(li);
                    return;
                }
            } catch (Exception ignored) {}
        }
        try {
            Intent gal = new Intent(Intent.ACTION_MAIN);
            gal.addCategory(Intent.CATEGORY_APP_GALLERY);
            gal.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(gal);
        } catch (Exception ignored) {}
    }

    private void refreshAdbStatusAsync() {
        new Thread(() -> {
            try {
                SonuBridgeService s = SonuBridgeService.INSTANCE;
                if (s == null || !s.connected) return;
                JSONObject r = s.httpGetJson("/api/mobile/adb_status");
                if (r != null && r.optBoolean("adb_connected", false)) {
                    final String serial = r.optString("serial", "Wireless ADB");
                    uiHandler.post(() -> {
                        if (adbStatusTextView != null) {
                            adbStatusTextView.setText("✅ Eligible App Scroll & Touch Active (Payment Apps Blocked, " + serial + ")");
                            adbStatusTextView.setTextColor(Color.parseColor("#6EE7B7"));
                        }
                    });
                }
            } catch (Exception ignored) {}
        }).start();
    }

    private void dispatchLocalMediaKey(int keyCode) {
        vibrateGentle();
        try {
            AudioManager am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
            if (am != null) {
                long t = SystemClock.uptimeMillis();
                am.dispatchMediaKeyEvent(new KeyEvent(t, t, KeyEvent.ACTION_DOWN, keyCode, 0));
                am.dispatchMediaKeyEvent(new KeyEvent(t, t, KeyEvent.ACTION_UP, keyCode, 0));
            }
        } catch (Exception ignored) {}
    }

    private void populate29AppsGrid(String filterText) {
        if (appsGridContainer == null) return;
        appsGridContainer.removeAllViews();
        String needle = filterText == null ? "" : filterText.trim().toLowerCase();
        LinearLayout curRow = null;
        int colIdx = 0;
        for (final String[] entry : ALL_29_FLAGSHIP_APPS) {
            final String label = entry[0];
            final String pkg = entry[1];
            final String fallback = entry[2];
            if (MobileAppSafety.isPaymentApp(pkg, label, ApplicationInfo.CATEGORY_UNDEFINED)) continue;
            if (!needle.isEmpty() && !label.toLowerCase().contains(needle) && !pkg.toLowerCase().contains(needle)) {
                continue;
            }
            if (curRow == null) {
                curRow = new LinearLayout(this);
                curRow.setOrientation(LinearLayout.HORIZONTAL);
                curRow.setPadding(0, dp(5), 0, 0);
            }
            Button btn = makeActionButton(label, "#271B36", v -> {
                if ("__gallery__".equals(pkg)) {
                    openNativePhoneGallery();
                } else {
                    launchQuickPackage(pkg, fallback);
                }
            });
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
            if (colIdx == 0) lp.rightMargin = dp(6);
            curRow.addView(btn, lp);
            colIdx++;
            if (colIdx == 2) {
                appsGridContainer.addView(curRow);
                curRow = null;
                colIdx = 0;
            }
        }
        if (curRow != null) {
            View spacer = new View(this);
            curRow.addView(spacer, new LinearLayout.LayoutParams(0, 1, 1f));
            appsGridContainer.addView(curRow);
        }
    }

    private void launchQuickPackage(String pkg, String fallbackUrl) {
        vibrateGentle();
        try {
            if ("android.settings.SETTINGS".equals(pkg)) {
                Intent st = new Intent(Settings.ACTION_SETTINGS);
                st.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(st);
                return;
            }
            if ("android.media.action.IMAGE_CAPTURE".equals(pkg)) {
                Intent cam = new Intent("android.media.action.STILL_IMAGE_CAMERA");
                cam.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                try {
                    startActivity(cam);
                    return;
                } catch (Exception ignored) {
                    Intent cam2 = new Intent("android.media.action.IMAGE_CAPTURE");
                    cam2.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    startActivity(cam2);
                    return;
                }
            }
            if ("android.intent.action.DIAL".equals(pkg)) {
                Intent dl = new Intent(Intent.ACTION_DIAL);
                dl.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(dl);
                return;
            }
            SonuBridgeService s = SonuBridgeService.INSTANCE;
            Intent li = getPackageManager().getLaunchIntentForPackage(pkg);
            if (li != null) {
                li.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(li);
                return;
            }
            if (s != null) {
                JSONObject fakeCmd = new JSONObject();
                fakeCmd.put("action", "open_app");
                JSONObject p = new JSONObject();
                p.put("package", pkg);
                p.put("app_name", pkg);
                fakeCmd.put("params", p);
            }
        } catch (Exception ignored) {}
        if (fallbackUrl != null && !fallbackUrl.isEmpty()) {
            try {
                Intent wi = new Intent(Intent.ACTION_VIEW, Uri.parse(fallbackUrl));
                wi.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(wi);
            } catch (Exception ignored) {}
        } else {
            Toast.makeText(this, "App not installed on this phone", Toast.LENGTH_SHORT).show();
        }
    }

    // ---------------- TAB 0: LIVE SMOOTH VOICE, QUICK ACTIONS & CHAT ----------------
    private View buildTabLiveVoiceAndChat() {
        ScrollView sv = new ScrollView(this);
        LinearLayout col = makePageColumn();

        // Hidden in Play-Protect-EFP-clean v2.5.5 build (zero Accessibility nag!)
        accHomeBannerBtn = makeActionButton(AppStrings.t(this, "acc_home_banner_btn"), "#4C1D95", v -> {
            vibrateGentle();
            selectTab(2);
        });
        accHomeBannerBtn.setVisibility(View.GONE);
        LinearLayout.LayoutParams accBanLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        accBanLp.bottomMargin = dp(10);
        col.addView(accHomeBannerBtn, accBanLp);

        SharedPreferences sp = getSharedPreferences(AppStrings.PREFS_NAME, MODE_PRIVATE);
        boolean isPtt = "ptt".equals(sp.getString("pref_voice_mode", "hf"));

        LinearLayout voiceCard = makeCard("#1B1326", "#F472B6");
        voiceCard.addView(makeSectionTitle(AppStrings.t(this, "voice_card_title")));

        voiceModeHintView = new TextView(this);
        voiceModeHintView.setText(AppStrings.t(this, isPtt ? "voice_card_hint_ptt" : "voice_card_hint_hf"));
        voiceModeHintView.setTextColor(Color.parseColor("#CBD5E1"));
        voiceModeHintView.setTextSize(11.3f);
        voiceModeHintView.setPadding(0, 0, 0, dp(8));
        voiceCard.addView(voiceModeHintView);

        LinearLayout vRow = new LinearLayout(this);
        vRow.setOrientation(LinearLayout.HORIZONTAL);
        btnMic = makeActionButton(AppStrings.t(this, isPtt ? "mic_ptt_hold" : "mic_off"), "#271B36", null);
        configureMicButtonInteraction(btnMic, isPtt);

        btnSpeaker = makeActionButton(AppStrings.t(this, "spk_off"), "#271B36", v -> {
            if (!ensureAgentMasterActive()) return;
            vibrateGentle();
            SonuBridgeService s = SonuBridgeService.INSTANCE;
            if (s != null) {
                s.setSpeakerStreamingByUser(!s.speakerStreaming);
                refreshUiState();
            }
        });
        addTwoButtons(vRow, btnMic, btnSpeaker);
        voiceCard.addView(vRow);

        btnBargeIn = makeActionButton("✋ Interrupt Sonu (Mic Stays Manual)", "#3B1936", v -> {
            if (!ensureAgentMasterActive()) return;
            vibrateGentle();
            SonuBridgeService s = SonuBridgeService.INSTANCE;
            if (s != null) {
                s.triggerManualBargeIn();
                if (!s.micStreaming) {
                    Toast.makeText(this, "Mic remains OFF. Use the Mic control to turn it on.", Toast.LENGTH_SHORT).show();
                }
                refreshUiState();
            }
        });
        LinearLayout.LayoutParams bargeLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        bargeLp.topMargin = dp(7);
        voiceCard.addView(btnBargeIn, bargeLp);
        col.addView(voiceCard);

        // Quick Actions (Localized Server + User Custom Shortcuts)
        LinearLayout qaCard = makeCard("#1B1326", "#312344");
        qaCard.addView(makeSectionTitle(AppStrings.t(this, "qa_title")));
        HorizontalScrollView hsv = new HorizontalScrollView(this);
        hsv.setHorizontalScrollBarEnabled(false);
        quickActionsRow = new LinearLayout(this);
        quickActionsRow.setOrientation(LinearLayout.HORIZONTAL);
        hsv.addView(quickActionsRow);
        qaCard.addView(hsv);
        populateQuickActionChips("[]");
        col.addView(qaCard);

        // Live Chat Card (Clean Fresh v2.5.5 Style)
        LinearLayout chatCard = makeCard("#1B1326", "#312344");
        chatCard.addView(makeSectionTitle(AppStrings.t(this, "chat_title")));

        chatHistoryView = new TextView(this);
        chatHistoryView.setText(savedChatLog.isEmpty() ? AppStrings.t(this, "chat_welcome") : savedChatLog);
        chatHistoryView.setTextColor(Color.parseColor("#E2E8F0"));
        chatHistoryView.setTextSize(12.8f);
        chatHistoryView.setPadding(dp(11), dp(9), dp(11), dp(11));
        GradientDrawable histBg = new GradientDrawable();
        histBg.setColor(Color.parseColor("#110B18"));
        histBg.setCornerRadius(dp(13));
        histBg.setStroke(dp(1), Color.parseColor("#2A1B3D"));
        chatHistoryView.setBackground(histBg);
        chatCard.addView(chatHistoryView);

        LinearLayout sendRow = new LinearLayout(this);
        sendRow.setOrientation(LinearLayout.HORIZONTAL);
        sendRow.setPadding(0, dp(10), 0, 0);
        chatInput = makeInput(AppStrings.t(this, "chat_hint"));
        LinearLayout.LayoutParams inLp = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        inLp.rightMargin = dp(8);
        sendRow.addView(chatInput, inLp);

        Button btnSend = makeActionButton(AppStrings.t(this, "send_btn"), "#BE185D", v -> {
            if (!ensureAgentMasterActive()) return;
            vibrateGentle();
            sendChatMessage(chatInput.getText().toString());
        });
        sendRow.addView(btnSend);
        chatCard.addView(sendRow);
        col.addView(chatCard);

        sv.addView(col);
        return sv;
    }

    private void configureMicButtonInteraction(Button button, boolean pttMode) {
        if (pttMode) {
            button.setOnClickListener(null);
            button.setOnTouchListener((v, ev) -> {
                if (!ensureAgentMasterActive()) return true;
                if (!ensurePermission(Manifest.permission.RECORD_AUDIO, "Microphone permission required")) return true;
                SonuBridgeService s = SonuBridgeService.INSTANCE;
                if (s == null) return true;
                int act = ev.getActionMasked();
                if (act == MotionEvent.ACTION_DOWN) {
                    vibrateGentle();
                    s.setMicStreaming(true);
                    refreshUiState();
                    return true;
                } else if (act == MotionEvent.ACTION_UP || act == MotionEvent.ACTION_CANCEL) {
                    s.setMicStreaming(false);
                    refreshUiState();
                    return true;
                }
                return false;
            });
        } else {
            button.setOnTouchListener(null);
            button.setOnClickListener(v -> {
                if (!ensureAgentMasterActive()) return;
                if (!ensurePermission(Manifest.permission.RECORD_AUDIO, "Microphone permission required")) return;
                if (Build.VERSION.SDK_INT >= 31
                        && ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_CONNECT)
                        != PackageManager.PERMISSION_GRANTED) {
                    ActivityCompat.requestPermissions(this, new String[]{Manifest.permission.BLUETOOTH_CONNECT}, REQ_PERMS);
                }
                vibrateGentle();
                SonuBridgeService s = SonuBridgeService.INSTANCE;
                if (s != null) {
                    s.setMicStreaming(!s.micStreaming);
                    refreshUiState();
                }
            });
        }
    }

    private void populateQuickActionChips(String jsonArrStr) {
        if (quickActionsRow == null) return;
        quickActionsRow.removeAllViews();
        String lang = AppStrings.getLang(this);
        try {
            // 1. User's custom shortcuts first!
            SharedPreferences sp = getSharedPreferences(AppStrings.PREFS_NAME, MODE_PRIVATE);
            JSONArray customArr = new JSONArray(sp.getString("custom_quick_actions_json", "[]"));
            for (int i = 0; i < customArr.length(); i++) {
                JSONObject c = customArr.getJSONObject(i);
                addChipButton("⭐ " + c.optString("label", "Custom"), c.optString("prompt", ""), "#3B1936");
            }

            // 2. Server / Default localized quick actions
            JSONArray arr = new JSONArray(jsonArrStr);
            if (arr.length() == 0) {
                arr.put(new JSONObject()
                        .put("label_en", "👀 Check PC Screen")
                        .put("label_bn", "👀 পিসি স্ক্রিন দেখুন")
                        .put("label_hi", "👀 पीसी स्क्रीन देखें")
                        .put("prompt", "Look at my PC screen and tell me what is running right now"));
                arr.put(new JSONObject()
                        .put("label_en", "🎵 Play Music")
                        .put("label_bn", "🎵 গান চালান")
                        .put("label_hi", "🎵 गाना चलाएं")
                        .put("prompt", "Play a relaxing song on YouTube"));
                arr.put(new JSONObject()
                        .put("label_en", "✨ Portrait Studio")
                        .put("label_bn", "✨ পোর্ট্রেট স্টুডিও")
                        .put("label_hi", "✨ पोर्ट्रेट स्टूडियो")
                        .put("prompt", "Create a cinematic portrait photo in Project Studio"));
                arr.put(new JSONObject()
                        .put("label_en", "🗣️ Talking Video")
                        .put("label_bn", "🗣️ টকিং ভিডিও")
                        .put("label_hi", "🗣️ टॉकिंग वीडियो")
                        .put("prompt", "Start a talking portrait lip-sync video project"));
            }
            for (int i = 0; i < arr.length(); i++) {
                JSONObject item = arr.getJSONObject(i);
                String lbl = item.optString("label_" + lang, "");
                if (lbl.isEmpty()) lbl = item.optString("label", "Action");
                addChipButton(lbl, item.optString("prompt", ""), "#2B1838");
            }
        } catch (Exception ignored) {
        }
    }

    private void addChipButton(String label, final String prompt, String bgHex) {
        Button chip = makeActionButton(label, bgHex, v -> {
            if (!ensureAgentMasterActive()) return;
            vibrateGentle();
            sendChatMessage(prompt);
        });
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.rightMargin = dp(8);
        quickActionsRow.addView(chip, lp);
    }

    private void sendChatMessage(String raw) {
        final String txt = raw == null ? "" : raw.trim();
        if (txt.isEmpty()) return;
        if (chatInput != null && txt.equals(chatInput.getText().toString().trim())) {
            chatInput.setText("");
        }
        appendChatLine(AppStrings.t(this, "chat_you") + txt);
        new Thread(() -> {
            try {
                SonuBridgeService s = SonuBridgeService.INSTANCE;
                if (s == null || s.baseUrl.isEmpty()) {
                    uiHandler.post(() -> appendChatLine(AppStrings.t(this, "chat_sent_fail")));
                    return;
                }
                JSONObject b = new JSONObject();
                b.put("device_id", s.deviceId);
                b.put("text", txt);
                JSONObject r = s.httpPostJson("/api/mobile/chat", b);
                final boolean ok = r != null && r.optBoolean("ok", false);
                uiHandler.post(() -> appendChatLine(AppStrings.t(this, ok ? "chat_sent_ok" : "chat_sent_fail")));
            } catch (Exception ignored) {
            }
        }).start();
    }

    private void appendChatLine(String line) {
        if (chatHistoryView == null) return;
        String cur = chatHistoryView.getText().toString();
        String next = cur + "\n" + line;
        if (next.length() > 1400) next = next.substring(next.length() - 1400);
        chatHistoryView.setText(next);
        savedChatLog = next;
    }

    // ---------------- TAB 1: LIVE VISION & RE-PAIR ----------------
    private View buildTabQrAndVision() {
        ScrollView sv = new ScrollView(this);
        LinearLayout col = makePageColumn();

        LinearLayout visCard = makeCard("#1B1326", "#F472B6");
        visCard.addView(makeSectionTitle(AppStrings.t(this, "vis_card_title")));
        LinearLayout camRow = new LinearLayout(this);
        camRow.setOrientation(LinearLayout.HORIZONTAL);
        btnCamBack = makeActionButton(AppStrings.t(this, "cam_back"), "#271B36", v -> toggleCamera("back"));
        btnCamFront = makeActionButton(AppStrings.t(this, "cam_front"), "#271B36", v -> toggleCamera("front"));
        addTwoButtons(camRow, btnCamBack, btnCamFront);
        visCard.addView(camRow);

        btnScreen = makeActionButton(AppStrings.t(this, "screen_share_start"), "#271B36", v -> {
            if (!ensureAgentMasterActive()) return;
            vibrateGentle();
            SonuBridgeService s = SonuBridgeService.INSTANCE;
            if (s != null && s.screenSharing) {
                s.stopScreenShare();
                refreshUiState();
            } else {
                requestScreenCapture();
            }
        });
        LinearLayout.LayoutParams scLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        scLp.topMargin = dp(8);
        visCard.addView(btnScreen, scLp);

        LinearLayout proCapRow = new LinearLayout(this);
        proCapRow.setOrientation(LinearLayout.HORIZONTAL);
        proCapRow.setPadding(0, dp(8), 0, 0);
        Button btnSnapPhoto = makeActionButton("📸 Snap Photo", "#0F766E", v -> {
            if (!ensureAgentMasterActive()) return;
            if (!ensurePermission(Manifest.permission.CAMERA, AppStrings.t(this, "qr_cam_perm_needed"))) return;
            vibrateGentle();
            Toast.makeText(this, "📸 Capturing HD photo...", Toast.LENGTH_SHORT).show();
            new Thread(() -> {
                SonuBridgeService s = SonuBridgeService.INSTANCE;
                if (s == null) return;
                String facing = "front".equals(s.cameraFacing) ? "front" : "back";
                final String[] res = s.captureHighResPhotoSync(facing);
                uiHandler.post(() -> {
                    if (res != null && !res[0].isEmpty()) {
                        Toast.makeText(MainActivity.this, "✅ Saved to Gallery: " + res[0], Toast.LENGTH_LONG).show();
                    } else {
                        Toast.makeText(MainActivity.this, "⚠️ Camera busy or unavailable", Toast.LENGTH_SHORT).show();
                    }
                });
            }).start();
        });
        btnVideoRecord = makeActionButton("🎥 Record Video", "#9F1239", v -> {
            if (!ensureAgentMasterActive()) return;
            if (!ensurePermission(Manifest.permission.CAMERA, AppStrings.t(this, "qr_cam_perm_needed"))) return;
            vibrateGentle();
            new Thread(() -> {
                SonuBridgeService s = SonuBridgeService.INSTANCE;
                if (s == null) return;
                if (s.videoRecording) {
                    final String saved = s.stopPhoneVideoRecording();
                    uiHandler.post(() -> {
                        Toast.makeText(MainActivity.this, "✅ Saved MP4: " + saved, Toast.LENGTH_LONG).show();
                        refreshUiState();
                    });
                } else {
                    String facing = "front".equals(s.cameraFacing) ? "front" : "back";
                    final String started = s.startPhoneVideoRecording(facing, 120);
                    uiHandler.post(() -> {
                        if (!started.isEmpty()) {
                            Toast.makeText(MainActivity.this, "🔴 Recording MP4 -> " + started, Toast.LENGTH_SHORT).show();
                        } else {
                            Toast.makeText(MainActivity.this, "⚠️ Could not start MP4 recording", Toast.LENGTH_SHORT).show();
                        }
                        refreshUiState();
                    });
                }
            }).start();
        });
        addTwoButtons(proCapRow, btnSnapPhoto, btnVideoRecord);
        visCard.addView(proCapRow);
        col.addView(visCard);

        LinearLayout qrCard = makeCard("#1B1326", "#312344");
        qrCard.addView(makeSectionTitle(AppStrings.t(this, "qr_rescan_title")));
        Button btnScanNow = makeActionButton(AppStrings.t(this, "qr_rescan_btn"), "#DB2777", v -> {
            vibrateGentle();
            Intent scanIn = new Intent(this, QrScannerActivity.class);
            startActivityForResult(scanIn, REQ_QR_SCANNER);
        });
        qrCard.addView(btnScanNow);

        SharedPreferences sp = getSharedPreferences(AppStrings.PREFS_NAME, MODE_PRIVATE);
        PairingSecretStore.clearLegacyPairingUrl(this);
        pairUrlInput = makeInput("http://192.168.x.x:8765/pair?t=...");
        // Do not persist the QR URL: it contains both the bearer token and HMAC key.
        pairUrlInput.setText(sp.getString("base_url", ""));
        LinearLayout.LayoutParams pLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        pLp.topMargin = dp(10);
        qrCard.addView(pairUrlInput, pLp);

        LinearLayout linkRow = new LinearLayout(this);
        linkRow.setOrientation(LinearLayout.HORIZONTAL);
        linkRow.setPadding(0, dp(8), 0, 0);
        Button btnPaste = makeActionButton(AppStrings.t(this, "qr_paste_btn"), "#271B36", v -> {
            ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
            if (cm != null && cm.hasPrimaryClip() && cm.getPrimaryClip() != null && cm.getPrimaryClip().getItemCount() > 0) {
                CharSequence cs = cm.getPrimaryClip().getItemAt(0).getText();
                if (cs != null) {
                    pairUrlInput.setText(cs.toString().trim());
                    applyPairingUrl(cs.toString().trim());
                }
            }
        });
        Button btnApply = makeActionButton(AppStrings.t(this, "qr_connect_btn"), "#0284C7", v ->
                applyPairingUrl(pairUrlInput.getText().toString().trim()));
        addTwoButtons(linkRow, btnPaste, btnApply);
        qrCard.addView(linkRow);
        col.addView(qrCard);

        sv.addView(col);
        return sv;
    }

    private void toggleCamera(String targetFacing) {
        if (!ensureAgentMasterActive()) return;
        if (!ensurePermission(Manifest.permission.CAMERA, AppStrings.t(this, "qr_cam_perm_needed"))) return;
        vibrateGentle();
        SonuBridgeService s = SonuBridgeService.INSTANCE;
        if (s != null) {
            String next = targetFacing.equals(s.cameraFacing) ? "off" : targetFacing;
            s.switchCamera(next);
            refreshUiState();
        }
    }

    /** Map a touch through the live ImageView's FIT_CENTER letterbox and zoom transform. */
    private float[] mapPcScreenTouchToNorm(float frameX, float frameY) {
        ImageView imageView = pcLiveScreenView;
        if (imageView == null || imageView.getDrawable() == null) return null;
        int sourceWidth = imageView.getDrawable().getIntrinsicWidth();
        int sourceHeight = imageView.getDrawable().getIntrinsicHeight();
        int viewWidth = imageView.getWidth();
        int viewHeight = imageView.getHeight();
        if (sourceWidth <= 0 || sourceHeight <= 0 || viewWidth <= 0 || viewHeight <= 0) return null;

        float scaleX = imageView.getScaleX();
        float scaleY = imageView.getScaleY();
        if (scaleX <= 0f || scaleY <= 0f) return null;
        float localX = (frameX - imageView.getLeft() - imageView.getTranslationX() - imageView.getPivotX()) / scaleX
                + imageView.getPivotX();
        float localY = (frameY - imageView.getTop() - imageView.getTranslationY() - imageView.getPivotY()) / scaleY
                + imageView.getPivotY();

        float contentWidth = Math.max(0f, viewWidth - imageView.getPaddingLeft() - imageView.getPaddingRight());
        float contentHeight = Math.max(0f, viewHeight - imageView.getPaddingTop() - imageView.getPaddingBottom());
        if (contentWidth <= 0f || contentHeight <= 0f) return null;
        float fitScale = Math.min(contentWidth / sourceWidth, contentHeight / sourceHeight);
        if (!(fitScale > 0f) || Float.isNaN(fitScale) || Float.isInfinite(fitScale)) return null;
        float imageLeft = imageView.getPaddingLeft() + (contentWidth - sourceWidth * fitScale) / 2f;
        float imageTop = imageView.getPaddingTop() + (contentHeight - sourceHeight * fitScale) / 2f;
        float imageX = (localX - imageLeft) / fitScale;
        float imageY = (localY - imageTop) / fitScale;
        // Ignore letterbox taps instead of clamping them onto an unrelated edge control.
        if (imageX < 0f || imageY < 0f || imageX >= sourceWidth || imageY >= sourceHeight) return null;
        return new float[]{imageX / sourceWidth, imageY / sourceHeight};
    }

    private void applyPcScreenZoomAndPan() {
        if (pcLiveScreenView == null) return;
        pcScreenZoom = Math.max(1.0f, Math.min(4.0f, pcScreenZoom));
        if (pcScreenZoom <= 1.01f) {
            pcScreenZoom = 1.0f;
            pcScreenPanX = 0f;
            pcScreenPanY = 0f;
        } else {
            float contentWidth = pcLiveScreenView.getWidth();
            float contentHeight = pcLiveScreenView.getHeight();
            float maxPanX = Math.max(0f, (contentWidth * (pcScreenZoom - 1.0f)) / 2.0f);
            float maxPanY = Math.max(0f, (contentHeight * (pcScreenZoom - 1.0f)) / 2.0f);
            pcScreenPanX = Math.max(-maxPanX, Math.min(maxPanX, pcScreenPanX));
            pcScreenPanY = Math.max(-maxPanY, Math.min(maxPanY, pcScreenPanY));
        }
        pcLiveScreenView.setScaleX(pcScreenZoom);
        pcLiveScreenView.setScaleY(pcScreenZoom);
        pcLiveScreenView.setTranslationX(pcScreenPanX);
        pcLiveScreenView.setTranslationY(pcScreenPanY);
        if (btnZoomResetLabel != null) {
            int pct = Math.round(pcScreenZoom * 100f);
            btnZoomResetLabel.setText("🔎 " + pct + "%");
        }
    }

    private void adjustPcScreenZoom(float delta) {
        if (delta == 0f) {
            pcScreenZoom = 1.0f;
            pcScreenPanX = 0f;
            pcScreenPanY = 0f;
        } else {
            pcScreenZoom = Math.max(1.0f, Math.min(4.0f, pcScreenZoom + delta));
        }
        applyPcScreenZoomAndPan();
    }

    private void updatePcLiveScreenToggleVisuals() {
        if (btnTogglePcLiveScreen != null) {
            btnTogglePcLiveScreen.setText(pcLiveScreenEnabled ? "🟢 LIVE ON" : "⚪ LIVE OFF");
            GradientDrawable tBg = new GradientDrawable();
            tBg.setColor(Color.parseColor(pcLiveScreenEnabled ? "#059669" : "#271B36"));
            tBg.setCornerRadius(dp(99));
            tBg.setStroke(dp(1), Color.parseColor(pcLiveScreenEnabled ? "#6EE7B7" : "#F472B6"));
            btnTogglePcLiveScreen.setBackground(tBg);
        }
        if (!pcLiveScreenEnabled) {
            pcScreenZoom = 1.0f;
            pcScreenPanX = 0f;
            pcScreenPanY = 0f;
            applyPcScreenZoomAndPan();
            if (pcLiveScreenView != null) {
                pcLiveScreenView.setImageBitmap(null);
            }
            if (pcScreenHintView != null) {
                pcScreenHintView.setVisibility(View.VISIBLE);
                pcScreenHintView.setText("🖥 Live PC Screen is OFF\nTap LIVE OFF at the top-right to start viewing\n(Touchpad & arrows work anytime)");
                pcScreenHintView.setTextColor(Color.parseColor("#94A3B8"));
            }
        } else {
            if (pcScreenHintView != null) {
                pcScreenHintView.setVisibility(View.VISIBLE);
                pcScreenHintView.setText("🖥 Connecting to Live PC Screen...\nHD on strong Wi-Fi · data-saving on mobile data\nPinch or use 🔍+/− to zoom · Tap to click");
                pcScreenHintView.setTextColor(Color.parseColor("#94A3B8"));
            }
        }
    }

    // ---------------- TAB 3: LIVE PC DESKTOP SCREEN (DEFAULT OFF, RIGHT-SIDE TOGGLE + ZOOM IN/OUT) ----------------
    private View buildTabPcRemoteTrackpad() {
        ScrollView sv = new ScrollView(this);
        LinearLayout col = makePageColumn();

        LinearLayout padCard = makeCard("#1B1326", "#38BDF8");

        // Title on Left + Live Screen ON/OFF Toggle Button on the RIGHT side (default OFF)
        LinearLayout topCtrlRow = new LinearLayout(this);
        topCtrlRow.setOrientation(LinearLayout.HORIZONTAL);
        topCtrlRow.setGravity(Gravity.CENTER_VERTICAL);
        topCtrlRow.setPadding(0, 0, 0, dp(8));

        TextView rTitle = new TextView(this);
        rTitle.setText("🖥 Live PC Screen & Remote");
        rTitle.setTextColor(Color.parseColor("#F9A8D4"));
        rTitle.setTextSize(13.8f);
        rTitle.setTypeface(Typeface.DEFAULT_BOLD);
        LinearLayout.LayoutParams titleLp = new LinearLayout.LayoutParams(
                0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        topCtrlRow.addView(rTitle, titleLp);

        btnTogglePcLiveScreen = new Button(this);
        btnTogglePcLiveScreen.setAllCaps(false);
        btnTogglePcLiveScreen.setTextColor(Color.WHITE);
        btnTogglePcLiveScreen.setTextSize(11.2f);
        btnTogglePcLiveScreen.setTypeface(Typeface.DEFAULT_BOLD);
        btnTogglePcLiveScreen.setMinimumHeight(0);
        btnTogglePcLiveScreen.setMinimumWidth(0);
        btnTogglePcLiveScreen.setMinHeight(0);
        btnTogglePcLiveScreen.setMinWidth(0);
        btnTogglePcLiveScreen.setPadding(dp(13), dp(6), dp(13), dp(6));
        btnTogglePcLiveScreen.setOnClickListener(v -> {
            if (!ensureAgentMasterActive()) return;
            vibrateGentle();
            pcLiveScreenEnabled = !pcLiveScreenEnabled;
            if (pcLiveScreenEnabled) {
                SonuBridgeService service = SonuBridgeService.INSTANCE;
                if (service != null) {
                    service.pcScreenError = "";
                    service.pcScreenEndpointMissing = false;
                    service.latestWsPcScreenBytes = null;
                    service.latestWsPcScreenTs = 0L;
                }
            }
            updatePcLiveScreenToggleVisuals();
        });
        LinearLayout.LayoutParams tglLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        tglLp.gravity = Gravity.END | Gravity.CENTER_VERTICAL;
        tglLp.leftMargin = dp(8);
        topCtrlRow.addView(btnTogglePcLiveScreen, tglLp);
        padCard.addView(topCtrlRow);

        // 1. Live PC Desktop Monitor Frame on Top (Clipped for clean Zoom In / Zoom Out & Pinch-to-Zoom!)
        FrameLayout monitorFrame = new FrameLayout(this);
        pcMonitorFrame = monitorFrame;
        monitorFrame.setClipChildren(true);
        monitorFrame.setClipToPadding(true);
        GradientDrawable padBg = new GradientDrawable();
        padBg.setColor(Color.parseColor("#08050D"));
        padBg.setCornerRadius(dp(14));
        padBg.setStroke(dp(2), Color.parseColor("#38BDF8"));
        monitorFrame.setBackground(padBg);
        monitorFrame.setPadding(dp(3), dp(3), dp(3), dp(3));

        pcLiveScreenView = new ImageView(this);
        pcLiveScreenView.setScaleType(ImageView.ScaleType.FIT_CENTER);
        monitorFrame.addView(pcLiveScreenView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));

        pcScreenHintView = new TextView(this);
        pcScreenHintView.setTextSize(11.4f);
        pcScreenHintView.setGravity(Gravity.CENTER);
        monitorFrame.addView(pcScreenHintView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));

        pcScaleDetector = new ScaleGestureDetector(this, new ScaleGestureDetector.SimpleOnScaleGestureListener() {
            @Override
            public boolean onScale(ScaleGestureDetector detector) {
                if (!pcLiveScreenEnabled) return false;
                pcScreenZoom = Math.max(1.0f, Math.min(4.0f, pcScreenZoom * detector.getScaleFactor()));
                applyPcScreenZoomAndPan();
                return true;
            }
        });

        updatePcLiveScreenToggleVisuals();

        monitorFrame.setOnTouchListener((v, ev) -> {
            if (!AppStrings.isAgentMasterOn(this)) return false;
            v.getParent().requestDisallowInterceptTouchEvent(true);
            if (pcLiveScreenEnabled && pcScaleDetector != null) {
                pcScaleDetector.onTouchEvent(ev);
                if (pcScaleDetector.isInProgress() || ev.getPointerCount() > 1) {
                    movedDuringTouch = true;
                    return true;
                }
            }
            float spdMul = getTrackpadSpeedMultiplier();
            switch (ev.getActionMasked()) {
                case MotionEvent.ACTION_DOWN:
                    lastTouchX = ev.getX();
                    lastTouchY = ev.getY();
                    touchDownMs = System.currentTimeMillis();
                    movedDuringTouch = false;
                    return true;
                case MotionEvent.ACTION_MOVE:
                    float rawDx = ev.getX() - lastTouchX;
                    float rawDy = ev.getY() - lastTouchY;
                    if (pcLiveScreenEnabled && pcScreenZoom > 1.02f) {
                        if (Math.abs(rawDx) > 1.5f || Math.abs(rawDy) > 1.5f) {
                            movedDuringTouch = true;
                            lastTouchX = ev.getX();
                            lastTouchY = ev.getY();
                            pcScreenPanX += rawDx;
                            pcScreenPanY += rawDy;
                            applyPcScreenZoomAndPan();
                        }
                    } else {
                        float dx = rawDx * spdMul;
                        float dy = rawDy * spdMul;
                        if (Math.abs(dx) > 1.5f || Math.abs(dy) > 1.5f) {
                            movedDuringTouch = true;
                            lastTouchX = ev.getX();
                            lastTouchY = ev.getY();
                            sendPcRemote("move", "dx", Math.round(dx), "dy", Math.round(dy));
                        }
                    }
                    return true;
                case MotionEvent.ACTION_UP:
                    if (!movedDuringTouch && (System.currentTimeMillis() - touchDownMs) < 280L) {
                        vibrateGentle();
                        if (pcLiveScreenEnabled) {
                            float[] normalized = mapPcScreenTouchToNorm(ev.getX(), ev.getY());
                            if (normalized != null) {
                                sendPcRemoteNormTap(normalized[0], normalized[1]);
                            }
                        } else {
                            sendPcRemoteStr("click", "button", "left");
                        }
                    }
                    return true;
            }
            return false;
        });
        padCard.addView(monitorFrame, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, dp(260)));

        // 1b. Live PC Screen Zoom Out / Reset / Zoom In Control Row
        LinearLayout zoomRow = new LinearLayout(this);
        zoomRow.setOrientation(LinearLayout.HORIZONTAL);
        zoomRow.setPadding(0, dp(7), 0, 0);
        Button btnZoomOut = makeActionButton("🔍 − Zoom Out", "#271B36", v -> {
            vibrateGentle();
            adjustPcScreenZoom(-0.5f);
        });
        btnZoomResetLabel = makeActionButton("🔎 100%", "#1E293B", v -> {
            vibrateGentle();
            adjustPcScreenZoom(0f);
        });
        Button btnZoomIn = makeActionButton("🔍 + Zoom In", "#271B36", v -> {
            vibrateGentle();
            adjustPcScreenZoom(0.5f);
        });
        addThreeButtons(zoomRow, btnZoomOut, btnZoomResetLabel, btnZoomIn);
        padCard.addView(zoomRow);

        btnArrowModeToggle = makeActionButton("🧭 Arrows: Pan Zoomed Screen (Tap to switch to Mouse)", "#1E293B", v -> {
            vibrateGentle();
            pcArrowPansZoomedView = !pcArrowPansZoomedView;
            btnArrowModeToggle.setText(pcArrowPansZoomedView
                    ? "🧭 Arrows: Pan Zoomed Screen (Tap to switch to Mouse)"
                    : "🖱 Arrows: Move PC Mouse Cursor (Tap to switch to Pan)");
        });
        LinearLayout.LayoutParams amLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        amLp.topMargin = dp(6);
        padCard.addView(btnArrowModeToggle, amLp);

        // 2. 4-Way Directional Pan & Cursor Buttons (Up, Down, Left, Right)
        LinearLayout arrowRow = new LinearLayout(this);
        arrowRow.setOrientation(LinearLayout.HORIZONTAL);
        arrowRow.setPadding(0, dp(8), 0, 0);
        Button btnArrUp = makeHoldableArrowButton("⬆ Up", 0, -34);
        Button btnArrDn = makeHoldableArrowButton("⬇ Down", 0, 34);
        Button btnArrLt = makeHoldableArrowButton("⬅ Left", -34, 0);
        Button btnArrRt = makeHoldableArrowButton("➡ Right", 34, 0);
        addFourButtons(arrowRow, btnArrUp, btnArrDn, btnArrLt, btnArrRt);
        padCard.addView(arrowRow);

        // 3. Left Click & Right Click Buttons (v2.5.5 Same-to-Same)
        LinearLayout clickRow = new LinearLayout(this);
        clickRow.setOrientation(LinearLayout.HORIZONTAL);
        clickRow.setPadding(0, dp(6), 0, 0);
        Button bLeft = makeActionButton(AppStrings.t(this, "left_click"), "#271B36", v -> {
            if (!ensureAgentMasterActive()) return;
            vibrateGentle();
            sendPcRemoteStr("click", "button", "left");
        });
        Button bRight = makeActionButton(AppStrings.t(this, "right_click"), "#271B36", v -> {
            if (!ensureAgentMasterActive()) return;
            vibrateGentle();
            sendPcRemoteStr("click", "button", "right");
        });
        addTwoButtons(clickRow, bLeft, bRight);
        padCard.addView(clickRow);

        // 4. Scroll Up & Scroll Down Buttons (v2.5.5 Same-to-Same)
        LinearLayout scrRow = new LinearLayout(this);
        scrRow.setOrientation(LinearLayout.HORIZONTAL);
        scrRow.setPadding(0, dp(6), 0, 0);
        Button bUp = makeActionButton(AppStrings.t(this, "scroll_up"), "#271B36", v -> {
            if (!ensureAgentMasterActive()) return;
            sendPcRemote("scroll", "dy", 240, "dx", 0);
        });
        Button bDn = makeActionButton(AppStrings.t(this, "scroll_down"), "#271B36", v -> {
            if (!ensureAgentMasterActive()) return;
            sendPcRemote("scroll", "dy", -240, "dx", 0);
        });
        addTwoButtons(scrRow, bUp, bDn);
        padCard.addView(scrRow);
        col.addView(padCard);

        // Compact PC Media Strip (v2.5.5 Same-to-Same)
        LinearLayout mediaCard = makeCard("#1B1326", "#312344");
        mediaCard.addView(makeSectionTitle(AppStrings.t(this, "media_title")));
        LinearLayout mRow = new LinearLayout(this);
        mRow.setOrientation(LinearLayout.HORIZONTAL);
        Button bPlay = makeActionButton("⏯ Play", "#271B36", v -> {
            if (!ensureAgentMasterActive()) return;
            vibrateGentle();
            sendPcRemoteStr("key", "key", "playpause");
        });
        Button bMute = makeActionButton("🔇 Mute", "#271B36", v -> {
            if (!ensureAgentMasterActive()) return;
            vibrateGentle();
            sendPcRemoteStr("key", "key", "volumemute");
        });
        Button bVm = makeActionButton("🔉 -", "#271B36", v -> {
            if (!ensureAgentMasterActive()) return;
            sendPcRemoteStr("key", "key", "volumedown");
        });
        Button bVp = makeActionButton("🔊 +", "#271B36", v -> {
            if (!ensureAgentMasterActive()) return;
            sendPcRemoteStr("key", "key", "volumeup");
        });
        addFourButtons(mRow, bPlay, bMute, bVm, bVp);
        mediaCard.addView(mRow);
        col.addView(mediaCard);

        sv.addView(col);
        return sv;
    }

    private void performArrowStep(int stepDx, int stepDy) {
        if (pcLiveScreenEnabled && pcScreenZoom > 1.02f && pcArrowPansZoomedView) {
            // Smooth 4-way viewport pan across zoomed Live PC Screen!
            // Up (stepDy < 0) moves image down (+panY) so upper region of PC screen comes into view;
            // Down (stepDy > 0) moves image up (-panY) so lower region comes into view;
            // Left (stepDx < 0) moves image right (+panX) so left region comes into view;
            // Right (stepDx > 0) moves image left (-panX) so right region comes into view.
            float panStepPx = dp(36) * Math.max(1.0f, pcScreenZoom * 0.55f);
            if (stepDx != 0) {
                pcScreenPanX += (stepDx < 0 ? panStepPx : -panStepPx);
            }
            if (stepDy != 0) {
                pcScreenPanY += (stepDy < 0 ? panStepPx : -panStepPx);
            }
            applyPcScreenZoomAndPan();
        } else {
            sendPcRemote("move", "dx", stepDx, "dy", stepDy);
        }
    }

    private Button makeHoldableArrowButton(String label, final int stepDx, final int stepDy) {
        Button b = makeActionButton(label, "#1E293B", null);
        b.setOnTouchListener((v, ev) -> {
            if (!AppStrings.isAgentMasterOn(this)) return false;
            switch (ev.getActionMasked()) {
                case MotionEvent.ACTION_DOWN:
                    v.getParent().requestDisallowInterceptTouchEvent(true);
                    vibrateGentle();
                    arrowHoldActive = true;
                    performArrowStep(stepDx, stepDy);
                    uiHandler.postDelayed(new Runnable() {
                        @Override
                        public void run() {
                            if (!arrowHoldActive || !v.isPressed()) return;
                            performArrowStep(stepDx, stepDy);
                            uiHandler.postDelayed(this, 65);
                        }
                    }, 180);
                    v.setPressed(true);
                    return true;
                case MotionEvent.ACTION_UP:
                case MotionEvent.ACTION_CANCEL:
                    arrowHoldActive = false;
                    v.setPressed(false);
                    return true;
            }
            return false;
        });
        return b;
    }

    private void sendPcRemoteNormTap(final float nx, final float ny) {
        new Thread(() -> {
            try {
                SonuBridgeService s = SonuBridgeService.INSTANCE;
                if (s == null || s.baseUrl.isEmpty()) return;
                JSONObject b = new JSONObject();
                b.put("device_id", s.deviceId);
                b.put("action", "tap_norm");
                b.put("nx", (double) nx);
                b.put("ny", (double) ny);
                b.put("button", "left");
                s.httpPostJson("/api/mobile/pc_remote", b);
            } catch (Exception ignored) {}
        }).start();
    }

    private float getTrackpadSpeedMultiplier() {
        String spd = getSharedPreferences(AppStrings.PREFS_NAME, MODE_PRIVATE).getString("pref_pad_speed", "med");
        if ("slow".equals(spd)) return 0.92f;
        if ("fast".equals(spd)) return 2.15f;
        return 1.45f;
    }

    private void sendPcRemote(String action, String k1, int v1, String k2, int v2) {
        SonuBridgeService s = SonuBridgeService.INSTANCE;
        if (s == null) return;
        try {
            JSONObject j = new JSONObject();
            j.put("action", action);
            j.put(k1, v1);
            j.put(k2, v2);
            s.sendPcRemoteAsync(j);
        } catch (Exception ignored) {
        }
    }

    private void sendPcRemoteStr(String action, String k1, String v1) {
        SonuBridgeService s = SonuBridgeService.INSTANCE;
        if (s == null) return;
        try {
            JSONObject j = new JSONObject();
            j.put("action", action);
            j.put(k1, v1);
            s.sendPcRemoteAsync(j);
        } catch (Exception ignored) {
        }
    }

    // ---------------- TAB 4: INSTANT FILE DROP, CLIPBOARD & OTA ----------------
    private View buildTabFileAndClipboardDrop() {
        ScrollView sv = new ScrollView(this);
        LinearLayout col = makePageColumn();

        LinearLayout fileCard = makeCard("#1B1326", "#10B981");
        fileCard.addView(makeSectionTitle(AppStrings.t(this, "file_title")));
        Button btnPick = makeActionButton(AppStrings.t(this, "file_pick_btn"), "#059669", v -> {
            if (!ensureAgentMasterActive()) return;
            vibrateGentle();
            Intent pick = new Intent(Intent.ACTION_OPEN_DOCUMENT);
            pick.addCategory(Intent.CATEGORY_OPENABLE);
            pick.setType("*/*");
            startActivityForResult(pick, REQ_PICK_FILE);
        });
        fileCard.addView(btnPick);

        dropStatusText = new TextView(this);
        dropStatusText.setText(AppStrings.t(this, "file_sub"));
        dropStatusText.setTextColor(Color.parseColor("#94A3B8"));
        dropStatusText.setTextSize(12f);
        dropStatusText.setPadding(0, dp(8), 0, 0);
        fileCard.addView(dropStatusText);
        col.addView(fileCard);

        LinearLayout cbCard = makeCard("#1B1326", "#312344");
        cbCard.addView(makeSectionTitle(AppStrings.t(this, "cb_title")));
        LinearLayout cbRow = new LinearLayout(this);
        cbRow.setOrientation(LinearLayout.HORIZONTAL);
        Button bPushCb = makeActionButton(AppStrings.t(this, "cb_push"), "#271B36", v -> {
            if (!ensureAgentMasterActive()) return;
            vibrateGentle();
            pushPhoneClipboardToPc();
        });
        Button bPullCb = makeActionButton(AppStrings.t(this, "cb_pull"), "#271B36", v -> {
            if (!ensureAgentMasterActive()) return;
            vibrateGentle();
            pullPcClipboardToPhone();
        });
        addTwoButtons(cbRow, bPushCb, bPullCb);
        cbCard.addView(cbRow);
        col.addView(cbCard);

        LinearLayout otaCard = makeCard("#1B1326", "#38BDF8");
        otaCard.addView(makeSectionTitle(AppStrings.t(this, "ota_title")));
        TextView otaDesc = new TextView(this);
        otaDesc.setText(AppStrings.t(this, "ota_desc"));
        otaDesc.setTextColor(Color.parseColor("#CBD5E1"));
        otaDesc.setTextSize(12f);
        otaDesc.setPadding(0, 0, 0, dp(8));
        otaCard.addView(otaDesc);

        Button btnOta = makeActionButton(AppStrings.t(this, "ota_btn"), "#0284C7", v -> {
            if (!ensureAgentMasterActive()) return;
            SonuBridgeService s = SonuBridgeService.INSTANCE;
            if (s == null || !s.connected) {
                Toast.makeText(this, AppStrings.t(this, "chat_sent_fail"), Toast.LENGTH_SHORT).show();
                return;
            }
            vibrateGentle();
            s.downloadAndInstallOtaApk(() -> Toast.makeText(this, "OTA download failed", Toast.LENGTH_SHORT).show());
        });
        otaCard.addView(btnOta);
        col.addView(otaCard);

        sv.addView(col);
        return sv;
    }

    private void pushPhoneClipboardToPc() {
        ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        if (cm == null || !cm.hasPrimaryClip() || cm.getPrimaryClip() == null || cm.getPrimaryClip().getItemCount() == 0) {
            return;
        }
        CharSequence cs = cm.getPrimaryClip().getItemAt(0).getText();
        final String txt = cs != null ? cs.toString() : "";
        if (txt.isEmpty()) return;
        new Thread(() -> {
            try {
                SonuBridgeService s = SonuBridgeService.INSTANCE;
                if (s == null) return;
                JSONObject r = s.httpPostJson("/api/mobile/clipboard", new JSONObject().put("text", txt));
                final boolean ok = r != null && r.optBoolean("ok", false);
                uiHandler.post(() -> Toast.makeText(this, ok ? "✓ PC Clipboard Synced" : "⚠️ Offline", Toast.LENGTH_SHORT).show());
            } catch (Exception ignored) {
            }
        }).start();
    }

    private void pullPcClipboardToPhone() {
        new Thread(() -> {
            try {
                SonuBridgeService s = SonuBridgeService.INSTANCE;
                if (s == null) return;
                JSONObject r = s.httpGetJson("/api/mobile/clipboard");
                final String txt = r != null ? r.optString("text", "") : "";
                uiHandler.post(() -> {
                    if (!txt.isEmpty()) {
                        ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
                        if (cm != null) cm.setPrimaryClip(ClipData.newPlainText("SonuPC", txt));
                        Toast.makeText(this, "✓ Copied from PC", Toast.LENGTH_SHORT).show();
                    }
                });
            } catch (Exception ignored) {
            }
        }).start();
    }

    // ---------------- TAB 5: CLEAN MINIMAL CUSTOMIZATION & 1-TO-1 LOCK (v2.5.5 SAME-TO-SAME) ----------------
    private View buildTabProCustomizeAndShield() {
        ScrollView sv = new ScrollView(this);
        LinearLayout col = makePageColumn();
        final SharedPreferences sp = getSharedPreferences(AppStrings.PREFS_NAME, MODE_PRIVATE);

        // 1. Live Language Selector Card (English · বাংলা · हिन्दी)
        LinearLayout langCard = makeCard("#1C1224", "#F472B6");
        langCard.addView(makeSectionTitle(AppStrings.t(this, "cust_lang_title")));
        langCard.addView(makeSegmentedRow(
                new String[]{"🇬🇧 English", "🇧🇩 বাংলা", "🇮🇳 हिन्दी"},
                new String[]{"en", "bn", "hi"},
                AppStrings.getLang(this),
                val -> {
                    AppStrings.setLang(this, val);
                    SonuBridgeService s = SonuBridgeService.INSTANCE;
                    if (s != null) s.updateLocalizedNotification();
                    buildFiveTabSuperAppUI();
                }));
        col.addView(langCard);

        // 2. Clean Voice & Audio Card (Only Essential Controls!)
        LinearLayout audioCard = makeCard("#1B1326", "#38BDF8");
        audioCard.addView(makeSectionTitle(AppStrings.t(this, "cust_audio_title")));

        audioCard.addView(makeSettingSubLabel(AppStrings.t(this, "cust_voice_mode")));
        audioCard.addView(makeSegmentedRow(
                new String[]{AppStrings.t(this, "mode_hf"), AppStrings.t(this, "mode_ptt")},
                new String[]{"hf", "ptt"},
                sp.getString("pref_voice_mode", "hf"),
                val -> {
                    sp.edit().putString("pref_voice_mode", val).apply();
                    buildFiveTabSuperAppUI();
                }));

        audioCard.addView(makeSettingSubLabel(AppStrings.t(this, "cust_out_target")));
        audioCard.addView(makeSegmentedRow(
                new String[]{
                        AppStrings.t(this, "out_auto"),
                        AppStrings.t(this, "out_bt"),
                        AppStrings.t(this, "out_spk")
                },
                new String[]{"auto_headset", "bluetooth", "speaker"},
                sp.getString("pref_audio_target", "auto_headset"),
                val -> {
                    sp.edit().putString("pref_audio_target", val).apply();
                    notifyServicePrefsChanged();
                    buildFiveTabSuperAppUI();
                }));
        col.addView(audioCard);

        // 3. Clean System Permissions & 1-to-1 Device Lock Card
        LinearLayout shieldCard = makeCard("#1B1326", "#10B981");
        shieldCard.addView(makeSectionTitle(AppStrings.t(this, "cust_shield_title")));

        btnBatteryStatus = makeActionButton(AppStrings.t(this, "btn_bat_open"), "#059669", v -> {
            try {
                Intent info = new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS);
                info.setData(Uri.fromParts("package", getPackageName(), null));
                startActivity(info);
            } catch (Exception ignored) {}
        });
        shieldCard.addView(btnBatteryStatus);

        Button btnGrantAv = makeActionButton(AppStrings.t(this, "btn_grant_perms"), "#271B36", v -> {
            String[] perms = Build.VERSION.SDK_INT >= 31
                    ? new String[]{Manifest.permission.RECORD_AUDIO, Manifest.permission.CAMERA, Manifest.permission.BLUETOOTH_CONNECT}
                    : new String[]{Manifest.permission.RECORD_AUDIO, Manifest.permission.CAMERA};
            ActivityCompat.requestPermissions(this, perms, REQ_PERMS);
        });
        LinearLayout.LayoutParams gLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        gLp.topMargin = dp(7);
        shieldCard.addView(btnGrantAv, gLp);

        Button btnUnpairReset = makeActionButton(getDisconnectMenuLabel(), "#7F1D1D", v -> {
            vibrateGentle();
            showQrDisconnectSecurityDialog();
        });
        LinearLayout.LayoutParams uLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        uLp.topMargin = dp(7);
        shieldCard.addView(btnUnpairReset, uLp);

        col.addView(shieldCard);
        sv.addView(col);
        return sv;
    }

    private interface ValueCallback {
        void onSelected(String value);
    }

    private interface BoolCallback {
        void onToggled(boolean enabled);
    }

    private TextView makeSettingSubLabel(String text) {
        TextView tv = new TextView(this);
        tv.setText(text);
        tv.setTextColor(Color.parseColor("#CBD5E1"));
        tv.setTextSize(12f);
        tv.setPadding(0, dp(8), 0, dp(5));
        return tv;
    }

    private View makeSegmentedRow(String[] labels, String[] values, String currentVal, final ValueCallback cb) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setPadding(dp(4), dp(4), dp(4), dp(4));
        GradientDrawable trackBg = new GradientDrawable();
        trackBg.setColor(Color.parseColor("#110B18"));
        trackBg.setCornerRadius(dp(13));
        trackBg.setStroke(dp(1), Color.parseColor("#2E1D42"));
        row.setBackground(trackBg);

        for (int i = 0; i < labels.length; i++) {
            final String vCode = values[i];
            boolean selected = vCode.equals(currentVal);
            Button pill = new Button(this);
            pill.setText(labels[i]);
            pill.setAllCaps(false);
            pill.setTextSize(11.5f);
            pill.setPadding(dp(4), dp(7), dp(4), dp(7));
            pill.setMinimumHeight(0);
            pill.setMinimumWidth(0);
            GradientDrawable pBg = new GradientDrawable();
            pBg.setCornerRadius(dp(10));
            if (selected) {
                pBg.setColor(Color.parseColor("#DB2777"));
                pBg.setStroke(dp(1), Color.parseColor("#F9A8D4"));
                pill.setTextColor(Color.WHITE);
                pill.setTypeface(Typeface.DEFAULT_BOLD);
            } else {
                pBg.setColor(Color.TRANSPARENT);
                pill.setTextColor(Color.parseColor("#94A3B8"));
            }
            pill.setBackground(pBg);
            pill.setOnClickListener(v -> {
                vibrateGentle();
                cb.onSelected(vCode);
            });
            row.addView(pill, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));
        }
        return row;
    }

    private View makeBooleanSwitchRow(String label, final boolean current, final BoolCallback cb) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(dp(12), dp(10), dp(10), dp(10));
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(Color.parseColor("#130C1C"));
        bg.setCornerRadius(dp(12));
        bg.setStroke(dp(1), Color.parseColor("#2E1D42"));
        row.setBackground(bg);

        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(8);
        row.setLayoutParams(lp);

        TextView tv = new TextView(this);
        tv.setText(label);
        tv.setTextColor(Color.parseColor("#E2E8F0"));
        tv.setTextSize(12.5f);
        row.addView(tv, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));

        Button sw = new Button(this);
        sw.setText(current ? "ON" : "OFF");
        sw.setAllCaps(false);
        sw.setTextSize(12.4f);
        sw.setTypeface(Typeface.DEFAULT_BOLD);
        sw.setTextColor(Color.WHITE);
        sw.setMinimumWidth(0);
        sw.setMinimumHeight(dp(36));
        sw.setPadding(dp(16), dp(7), dp(16), dp(7));
        GradientDrawable sBg = new GradientDrawable();
        sBg.setCornerRadius(dp(99));
        sBg.setColor(Color.parseColor(current ? "#059669" : "#334155"));
        sBg.setStroke(dp(1), Color.parseColor(current ? "#6EE7B7" : "#64748B"));
        sw.setBackground(sBg);
        sw.setOnClickListener(v -> cb.onToggled(!current));
        row.addView(sw);
        return row;
    }

    private void notifyServicePrefsChanged() {
        SonuBridgeService s = SonuBridgeService.INSTANCE;
        if (s != null) {
            s.reloadCustomizationPrefs();
        }
    }

    private void applyKeepScreenAwakePref() {
        boolean awake = getSharedPreferences(AppStrings.PREFS_NAME, MODE_PRIVATE)
                .getBoolean("pref_keep_awake", true);
        if (awake) {
            getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        } else {
            getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        }
    }

    private void vibrateGentle() {
        try {
            boolean hap = getSharedPreferences(AppStrings.PREFS_NAME, MODE_PRIVATE)
                    .getBoolean("pref_haptic", true);
            if (!hap) return;
            Vibrator vib = (Vibrator) getSystemService(Context.VIBRATOR_SERVICE);
            if (vib != null && vib.hasVibrator()) {
                if (Build.VERSION.SDK_INT >= 26) {
                    vib.vibrate(VibrationEffect.createOneShot(18, VibrationEffect.DEFAULT_AMPLITUDE));
                } else {
                    vib.vibrate(18);
                }
            }
        } catch (Exception ignored) {
        }
    }

    private boolean isCurrentlyOnWifi() {
        try {
            ConnectivityManager cm = (ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE);
            if (cm == null) return false;
            Network net = cm.getActiveNetwork();
            if (net == null) return false;
            NetworkCapabilities caps = cm.getNetworkCapabilities(net);
            return caps != null && caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI);
        } catch (Exception e) {
            return false;
        }
    }

    // ------------------------------------------------------------------
    // Pairing URL Parser, Activity Results & Live Refresh
    // ------------------------------------------------------------------
    private void applyPairingUrl(String rawUrl) {
        if (rawUrl == null || rawUrl.trim().isEmpty()) return;
        try {
            Uri u = Uri.parse(rawUrl.trim());
            String tok = u.getQueryParameter("t");
            String pid = u.getQueryParameter("pid");
            String sk = u.getQueryParameter("sk");
            String lanParam = u.getQueryParameter("lan");
            String wanParam = u.getQueryParameter("wan");
            String lansParam = u.getQueryParameter("lans");
            String base = "";
            if ("http".equalsIgnoreCase(u.getScheme()) || "https".equalsIgnoreCase(u.getScheme())) {
                base = u.getScheme() + "://" + u.getHost() + (u.getPort() > 0 ? (":" + u.getPort()) : "");
            } else if ("sonu".equalsIgnoreCase(u.getScheme())) {
                String b = u.getQueryParameter("base");
                if (b != null) base = b;
            }
            if ((lanParam == null || lanParam.isEmpty()) && base.startsWith("http://")) {
                lanParam = base;
            }
            if ((wanParam == null || wanParam.isEmpty()) && base.startsWith("https://")) {
                wanParam = base;
            }
            String extraLanUrlsCsv = "";
            if (lansParam != null && !lansParam.isEmpty()) {
                int portNum = 8765;
                try {
                    if (lanParam != null && !lanParam.isEmpty()) {
                        int p = Uri.parse(lanParam).getPort();
                        if (p > 0) portNum = p;
                    }
                } catch (Exception ignored) {}
                StringBuilder sbLans = new StringBuilder();
                for (String ipItem : lansParam.split(",")) {
                    String tr = ipItem.trim();
                    if (tr.isEmpty()) continue;
                    String fullLan = tr.startsWith("http") ? tr : ("http://" + tr + ":" + portNum);
                    // Ignore unsafe optional LAN hints instead of rejecting a valid HTTPS QR.
                    if (!BridgeUrlPolicy.isAllowed(fullLan)) continue;
                    if (sbLans.length() > 0) sbLans.append(",");
                    sbLans.append(fullLan);
                }
                extraLanUrlsCsv = sbLans.toString();
            }

            // A Wi-Fi connection does not prove that the phone is on the PC's LAN.
            // Prefer the authenticated HTTPS route from the single QR whenever it
            // exists; retain only private-LAN endpoints as race/fallback candidates.
            if (lanParam != null && !lanParam.isEmpty() && !BridgeUrlPolicy.isAllowed(lanParam)) {
                lanParam = "";
            }
            if (wanParam != null && !wanParam.isEmpty() && !BridgeUrlPolicy.isAllowed(wanParam)) {
                wanParam = "";
            }
            if (wanParam != null && !wanParam.isEmpty()) {
                base = wanParam;
            } else if (lanParam != null && !lanParam.isEmpty()) {
                base = lanParam;
            }

            boolean unsafeCleartextEndpoint = !BridgeUrlPolicy.isAllowed(base);
            if (unsafeCleartextEndpoint) {
                Toast.makeText(this,
                        "For safety, HTTP pairing is limited to private LAN IPs; public endpoints must use HTTPS.",
                        Toast.LENGTH_LONG).show();
                return;
            }
            if (tok == null || tok.isEmpty() || pid == null || pid.isEmpty()
                    || sk == null || !sk.matches("(?i)[0-9a-f]{64}")) {
                Toast.makeText(this, "This pairing QR is incomplete or outdated. Generate a new SonuLink QR.", Toast.LENGTH_LONG).show();
                return;
            }

            if (!base.isEmpty() && tok != null && !tok.isEmpty()) {
                SharedPreferences spLock = getSharedPreferences(AppStrings.PREFS_NAME, MODE_PRIVATE);
                boolean alreadyPaired = AppStrings.isQrPairingCompleted(this)
                        && (!PairingSecretStore.get(this, "bound_pair_token").isEmpty()
                        || !PairingSecretStore.get(this, "pair_token").isEmpty());
                if (alreadyPaired && !matchesBoundPc(rawUrl)) {
                    showBlockedByOneToOneLockDialog();
                    return;
                }
                boolean secretsSaved = PairingSecretStore.put(this, "pair_token", tok)
                        && PairingSecretStore.put(this, "bound_pair_token", tok);
                if (pid != null && !pid.isEmpty()) {
                    secretsSaved = secretsSaved
                            && PairingSecretStore.put(this, "pair_id", pid)
                            && PairingSecretStore.put(this, "bound_pair_id", pid);
                } else {
                    PairingSecretStore.remove(this, "pair_id");
                    PairingSecretStore.remove(this, "bound_pair_id");
                }
                if (sk != null && !sk.isEmpty()) {
                    secretsSaved = secretsSaved && PairingSecretStore.put(this, "secret_key_hex", sk);
                } else {
                    PairingSecretStore.remove(this, "secret_key_hex");
                }
                if (!secretsSaved) {
                    PairingSecretStore.clear(this);
                    Toast.makeText(this, "Pairing was not saved because secure storage is unavailable.", Toast.LENGTH_LONG).show();
                    return;
                }
                AppStrings.setQrPairingCompleted(this, true);
                AppStrings.setAgentMasterOn(this, true);
                SharedPreferences.Editor pEd = spLock.edit()
                        .remove("last_pair_raw")
                        .putString("base_url", base)
                        .putString("bound_base_url", base);
                if (lanParam != null && !lanParam.isEmpty()) pEd.putString("lan_url", lanParam);
                if (wanParam != null && !wanParam.isEmpty()) pEd.putString("public_url", wanParam);
                if (!extraLanUrlsCsv.isEmpty()) pEd.putString("extra_lan_urls", extraLanUrlsCsv);
                pEd.apply();
                if (pairUrlInput != null) pairUrlInput.setText(base);
                Intent sIn = new Intent(this, SonuBridgeService.class);
                sIn.putExtra("base_url", base);
                sIn.putExtra("pair_token", tok);
                sIn.putExtra("force_reconnect", true);
                if (pid != null) sIn.putExtra("pair_id", pid);
                if (sk != null) sIn.putExtra("secret_key_hex", sk);
                if (lanParam != null) sIn.putExtra("lan_url", lanParam);
                if (wanParam != null) sIn.putExtra("public_url", wanParam);
                if (!extraLanUrlsCsv.isEmpty()) sIn.putExtra("extra_lan_urls", extraLanUrlsCsv);
                ContextCompat.startForegroundService(this, sIn);
                if (dashboardMounted) {
                    applyMasterPowerVisuals();
                    selectTab(0);
                }
            } else {
                Toast.makeText(this, AppStrings.t(this, "qr_invalid"), Toast.LENGTH_SHORT).show();
            }
        } catch (Exception e) {
            Toast.makeText(this, AppStrings.t(this, "qr_invalid"), Toast.LENGTH_SHORT).show();
        }
    }

    private void startBridgeService(String url, String token) {
        if (!AppStrings.isAgentMasterOn(this) || !AppStrings.isQrPairingCompleted(this)) return;
        Intent in = new Intent(this, SonuBridgeService.class);
        if (url != null) in.putExtra("base_url", url);
        if (token != null) in.putExtra("pair_token", token);
        ContextCompat.startForegroundService(this, in);
    }

    private void requestScreenCapture() {
        MediaProjectionManager mpm = (MediaProjectionManager) getSystemService(Context.MEDIA_PROJECTION_SERVICE);
        if (mpm != null) {
            startActivityForResult(mpm.createScreenCaptureIntent(), REQ_SCREEN_CAPTURE);
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, @NonNull String[] permissions, @NonNull int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_GATE_CAMERA) {
            if (grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                startGateCameraPreview();
            } else {
                if (gatePermBtn != null) gatePermBtn.setVisibility(View.VISIBLE);
                Toast.makeText(this, AppStrings.t(this, "qr_cam_perm_needed"), Toast.LENGTH_LONG).show();
            }
        } else if (requestCode == REQ_REQUEST_CAMERA) {
            String facing = pendingRequestedCameraFacing;
            pendingRequestedCameraFacing = "";
            if (grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED
                    && ensureAgentMasterActive()) {
                SonuBridgeService service = SonuBridgeService.INSTANCE;
                if (service != null) {
                    service.switchCamera("front".equalsIgnoreCase(facing) ? "front" : "back");
                    refreshUiState();
                } else {
                    Toast.makeText(this, "Paired camera service is unavailable. Retry the request.", Toast.LENGTH_LONG).show();
                }
            } else {
                Toast.makeText(this, "Camera permission was not granted; no phone camera was started.", Toast.LENGTH_LONG).show();
            }
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_QR_SCANNER && resultCode == RESULT_OK && data != null) {
            String scanned = data.getStringExtra("scanned_pair_url");
            if (scanned != null && !scanned.isEmpty()) {
                applyPairingUrl(scanned);
            }
        } else if (requestCode == REQ_QR_UNBIND_VERIFY && resultCode == RESULT_OK && data != null) {
            String scanned = data.getStringExtra("scanned_pair_url");
            if (scanned != null && !scanned.isEmpty()) {
                handleQrVerifiedUnbindScan(scanned);
            }
        } else if (requestCode == REQ_SCREEN_CAPTURE && resultCode == RESULT_OK && data != null) {
            Intent in = new Intent(this, SonuBridgeService.class);
            in.putExtra("mp_result_code", resultCode);
            in.putExtra("mp_data", data);
            ContextCompat.startForegroundService(this, in);
        } else if (requestCode == REQ_PICK_FILE && resultCode == RESULT_OK && data != null && data.getData() != null) {
            uploadSelectedFileToPc(data.getData());
        }
    }

    private void uploadSelectedFileToPc(final Uri uri) {
        if (dropStatusText != null) dropStatusText.setText("⏳ Uploading...");
        new Thread(() -> {
            try {
                SonuBridgeService s = SonuBridgeService.INSTANCE;
                if (s == null || !s.connected) return;
                String fileName = "mobile_file";
                try (Cursor c = getContentResolver().query(uri, null, null, null, null)) {
                    if (c != null && c.moveToFirst()) {
                        int idx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                        if (idx >= 0) fileName = c.getString(idx);
                    }
                }
                ByteArrayOutputStream bos = new ByteArrayOutputStream();
                try (InputStream is = getContentResolver().openInputStream(uri)) {
                    if (is == null) return;
                    byte[] buf = new byte[16384];
                    int n;
                    while ((n = is.read(buf)) > 0) {
                        bos.write(buf, 0, n);
                        if (bos.size() > 24 * 1024 * 1024) break;
                    }
                }
                JSONObject body = new JSONObject();
                body.put("filename", fileName);
                body.put("data_b64", Base64.encodeToString(bos.toByteArray(), Base64.NO_WRAP));
                JSONObject resp = s.httpPostJson("/api/mobile/file_upload", body);
                final boolean ok = resp != null && resp.optBoolean("ok", false);
                final String saved = resp != null ? resp.optString("saved_path", "") : "";
                uiHandler.post(() -> {
                    if (dropStatusText != null) {
                        dropStatusText.setText(ok ? ("✅ PC:\n" + saved) : "❌ Upload failed");
                    }
                });
            } catch (Exception ignored) {
            }
        }).start();
    }

    private void scheduleUiRefresh() {
        uiHandler.postDelayed(new Runnable() {
            @Override
            public void run() {
                if (!alive) return;
                if (dashboardMounted) {
                    refreshUiState();
                }
                uiHandler.postDelayed(this, 700);
            }
        }, 500);
    }

    private void refreshUiState() {
        if (!dashboardMounted) return;
        boolean masterOn = AppStrings.isAgentMasterOn(this);
        SonuBridgeService s = SonuBridgeService.INSTANCE;

        if (!masterOn) {
            if (avatarView != null) avatarView.setLiveState(false, false, false);
            if (statusLabel != null) {
                statusLabel.setText(AppStrings.t(this, "agent_off_status"));
                statusLabel.setTextColor(Color.parseColor("#FCA5A5"));
            }
            styleToggleButton(btnMic, false, "", AppStrings.t(this, "mic_off"), "#059669");
            styleToggleButton(btnSpeaker, false, "", AppStrings.t(this, "spk_off"), "#0284C7");
            styleToggleButton(btnCamBack, false, "", AppStrings.t(this, "cam_back"), "#7C3AED");
            styleToggleButton(btnCamFront, false, "", AppStrings.t(this, "cam_front"), "#7C3AED");
            styleToggleButton(btnScreen, false, "", AppStrings.t(this, "screen_share_start"), "#DB2777");
            return;
        }

        if (s == null) {
            if (avatarView != null) avatarView.setLiveState(false, false, true);
            return;
        }

        boolean voiceOn = s.micStreaming || s.speakerStreaming;
        if (avatarView != null) avatarView.setLiveState(s.connected, voiceOn, true);

        String routePretty = s.baseUrl.startsWith("https://")
                ? AppStrings.t(this, "route_cloud_edge")
                : AppStrings.t(this, "route_wifi_lan");

        if (s.connected) {
            String wsTag = s.wsConnected ? " · ⚡WS" : "";
            statusLabel.setText(AppStrings.t(this, "status_connected_prefix") + s.laptopName + " (" + routePretty + wsTag + ")");
            statusLabel.setTextColor(Color.parseColor("#6EE7B7"));
            pcHealthLabel.setText("💻 Connected PC v" + s.desktopVersion + " · CPU " + Math.round(s.pcCpuPct) + "% · RAM " + Math.round(s.pcRamPct) + "%");
            if (activeTaskPillView != null) {
                String badge = s.activeTasksBadge != null ? s.activeTasksBadge.trim() : "";
                if (!badge.isEmpty()) {
                    activeTaskPillView.setText(badge + "  ✕");
                    activeTaskPillView.setVisibility(View.VISIBLE);
                } else {
                    activeTaskPillView.setVisibility(View.GONE);
                }
            }
        } else if (s.deviceLockedRejected) {
            statusLabel.setText(AppStrings.t(this, "device_locked_status") + s.deviceLockedOwner + ")");
            statusLabel.setTextColor(Color.parseColor("#FCA5A5"));
            if (activeTaskPillView != null) activeTaskPillView.setVisibility(View.GONE);
        } else {
            statusLabel.setText(AppStrings.t(this, "status_searching") + "(" + routePretty + ")");
            statusLabel.setTextColor(Color.parseColor("#FDE68A"));
            if (activeTaskPillView != null) activeTaskPillView.setVisibility(View.GONE);
        }

        if (accHomeBannerBtn != null) {
            accHomeBannerBtn.setVisibility(View.GONE);
        }

        String niceAudio;
        if (!s.headsetName.isEmpty()) {
            niceAudio = s.headsetName;
        } else if ("bluetooth_headset".equals(s.audioRoute)) {
            niceAudio = AppStrings.t(this, "audio_bt_headset");
        } else if ("wired_headset".equals(s.audioRoute)) {
            niceAudio = AppStrings.t(this, "audio_wired_headset");
        } else {
            niceAudio = AppStrings.t(this, "audio_phone_speaker");
        }
        String netBadge = "4g_5g".equals(s.networkType) ? "4G/5G" : s.networkType.toUpperCase();
        routeLabel.setText("🎧 " + niceAudio + " · " + netBadge);

        boolean isPtt = "ptt".equals(getSharedPreferences(AppStrings.PREFS_NAME, MODE_PRIVATE).getString("pref_voice_mode", "hf"));
        styleToggleButton(
                btnMic,
                s.micStreaming,
                AppStrings.t(this, isPtt ? "mic_ptt_talking" : "mic_on"),
                AppStrings.t(this, isPtt ? "mic_ptt_hold" : "mic_off"),
                "#059669");
        styleToggleButton(btnSpeaker, s.speakerStreaming, AppStrings.t(this, "spk_on"), AppStrings.t(this, "spk_off"), "#0284C7");
        styleToggleButton(btnCamBack, "back".equals(s.cameraFacing), AppStrings.t(this, "cam_back_live"), AppStrings.t(this, "cam_back"), "#7C3AED");
        styleToggleButton(btnCamFront, "front".equals(s.cameraFacing), AppStrings.t(this, "cam_front_live"), AppStrings.t(this, "cam_front"), "#7C3AED");
        styleToggleButton(btnScreen, s.screenSharing, AppStrings.t(this, "screen_share_stop"), AppStrings.t(this, "screen_share_start"), "#DB2777");
        if (btnVideoRecord != null) {
            styleToggleButton(btnVideoRecord, s.videoRecording, "⏹ Stop Video", "🎥 Record Video", "#E11D48");
        }
        PowerManager pm = (PowerManager) getSystemService(Context.POWER_SERVICE);
        boolean batOk = pm != null && pm.isIgnoringBatteryOptimizations(getPackageName());
        if (assistantSetupBadge != null) {
            if (batOk) {
                assistantSetupBadge.setText("✅ Full Assistant Ready · 29 Flagship Apps · Payment Apps Blocked · Camera & Zero-Interference Audio Online!");
                assistantSetupBadge.setTextColor(Color.parseColor("#6EE7B7"));
            } else {
                assistantSetupBadge.setText("⚡ Tap '1. Unrestricted Battery' once so Realme/Android never pauses SONU AI in background.");
                assistantSetupBadge.setTextColor(Color.parseColor("#FDE68A"));
            }
        }

        if (s.serverQuickActionsJson != null && !s.serverQuickActionsJson.equals(lastQuickActionsSig)) {
            lastQuickActionsSig = s.serverQuickActionsJson;
            populateQuickActionChips(lastQuickActionsSig);
        }

        styleToggleButton(btnBatteryStatus, batOk, AppStrings.t(this, "btn_bat_ok"), AppStrings.t(this, "btn_bat_open"), "#059669");
    }

    private void styleToggleButton(Button b, boolean active, String onTxt, String offTxt, String onHex) {
        if (b == null) return;
        b.setText(active ? onTxt : offTxt);
        GradientDrawable gd = new GradientDrawable();
        gd.setColor(Color.parseColor(active ? onHex : "#271B36"));
        gd.setCornerRadius(dp(14));
        gd.setStroke(dp(1), Color.parseColor(active ? "#F9A8D4" : "#3E2C54"));
        b.setBackground(gd);
    }

    // ------------------------------------------------------------------
    // Clean UI Builder Helpers (Signature Dark-Rose Glassmorphic Theme)
    // ------------------------------------------------------------------
    private LinearLayout makePageColumn() {
        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        col.setPadding(dp(12), dp(4), dp(12), dp(18));
        return col;
    }

    private LinearLayout makeCard(String bgHex, String borderHex) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(14), dp(13), dp(14), dp(13));
        GradientDrawable gd = new GradientDrawable();
        gd.setColor(Color.parseColor(bgHex));
        gd.setCornerRadius(dp(18));
        gd.setStroke(dp(1), Color.parseColor(borderHex));
        card.setBackground(gd);
        if (Build.VERSION.SDK_INT >= 21) {
            card.setElevation(dp(2));
        }
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.bottomMargin = dp(10);
        card.setLayoutParams(lp);
        return card;
    }

    private TextView makeSectionTitle(String txt) {
        TextView tv = new TextView(this);
        tv.setText(txt);
        tv.setTextColor(Color.parseColor("#F9A8D4"));
        tv.setTextSize(13.5f);
        tv.setTypeface(Typeface.DEFAULT_BOLD);
        tv.setPadding(0, 0, 0, dp(8));
        return tv;
    }

    private EditText makeInput(String hint) {
        EditText et = new EditText(this);
        et.setHint(hint);
        et.setHintTextColor(Color.parseColor("#64748B"));
        et.setTextColor(Color.WHITE);
        et.setTextSize(12.2f);
        et.setSingleLine(true);
        et.setPadding(dp(10), dp(8), dp(10), dp(8));
        GradientDrawable gd = new GradientDrawable();
        gd.setColor(Color.parseColor("#0F0A17"));
        gd.setCornerRadius(dp(10));
        gd.setStroke(dp(1), Color.parseColor("#334155"));
        et.setBackground(gd);
        return et;
    }

    private Button makeActionButton(String text, String bgHex, View.OnClickListener listener) {
        Button b = new Button(this);
        b.setText(text);
        b.setAllCaps(false);
        b.setTextColor(Color.WHITE);
        b.setTextSize(12.8f);
        b.setTypeface(Typeface.DEFAULT_BOLD);
        b.setMinimumHeight(dp(44));
        b.setMinimumWidth(0);
        b.setMinHeight(dp(44));
        b.setMinWidth(0);
        b.setPadding(dp(13), dp(11), dp(13), dp(11));
        GradientDrawable gd = new GradientDrawable();
        gd.setColor(Color.parseColor(bgHex));
        gd.setCornerRadius(dp(14));
        gd.setStroke(dp(1), Color.parseColor("#3E2C54"));
        b.setBackground(gd);
        if (listener != null) b.setOnClickListener(listener);
        return b;
    }

    private void addTwoButtons(LinearLayout row, Button b1, Button b2) {
        LinearLayout.LayoutParams lp1 = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        lp1.rightMargin = dp(5);
        LinearLayout.LayoutParams lp2 = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        lp2.leftMargin = dp(5);
        row.addView(b1, lp1);
        row.addView(b2, lp2);
    }

    private void addThreeButtons(LinearLayout row, Button b1, Button b2, Button b3) {
        Button[] list = new Button[]{b1, b2, b3};
        for (int i = 0; i < list.length; i++) {
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
            if (i > 0) lp.leftMargin = dp(4);
            if (i < list.length - 1) lp.rightMargin = dp(4);
            row.addView(list[i], lp);
        }
    }

    private void addFourButtons(LinearLayout row, Button b1, Button b2, Button b3, Button b4) {
        Button[] list = new Button[]{b1, b2, b3, b4};
        for (int i = 0; i < list.length; i++) {
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
            if (i > 0) lp.leftMargin = dp(3);
            if (i < list.length - 1) lp.rightMargin = dp(3);
            row.addView(list[i], lp);
        }
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    // ------------------------------------------------------------------
    // Strict 1-to-1 Device Lock & QR-Verified Disconnect / Switch PC
    // ------------------------------------------------------------------
    private String getDisconnectMenuLabel() {
        String lang = AppStrings.getLang(this);
        if ("bn".equals(lang)) return "🔓 পিসি ডিসকানেক্ট / সুইচ (QR যাচাই)";
        if ("hi".equals(lang)) return "🔓 पीसी डिस्कनेक्ट / बदलें (QR सत्यापन)";
        return "🔓 Disconnect / Switch PC (QR Verify)";
    }

    private String getLockCardDescription() {
        String lang = AppStrings.getLang(this);
        if ("bn".equals(lang)) {
            return "Strict 1-to-1 নিরাপত্তা চালু আছে: একসাথে শুধুমাত্র ১টি কম্পিউটার/ল্যাপটপের সাথে সংযুক্ত থাকা যাবে। অন্য পিসিতে টেস্ট করতে হলে আগে বর্তমান পিসির QR স্ক্যান করে ডিসকানেক্ট করুন।";
        }
        if ("hi".equals(lang)) {
            return "सख्त 1-to-1 सुरक्षा सक्रिय है: एक समय में केवल 1 पीसी/लैपटॉप जुड़ सकता है। दूसरे कंप्यूटर से जोड़ने से पहले वर्तमान पीसी का QR स्कैन करके डिस्कनेक्ट करें।";
        }
        return "Strict 1-to-1 Security Active: Only 1 PC/Laptop can connect at a time. To test on another computer, disconnect from your current PC via QR scan first.";
    }

    private boolean matchesBoundPc(String candidateQrUrl) {
        if (candidateQrUrl == null || candidateQrUrl.trim().isEmpty()) return false;
        try {
            SharedPreferences sp = getSharedPreferences(AppStrings.PREFS_NAME, MODE_PRIVATE);
            String curTok = PairingSecretStore.get(this, "bound_pair_token").trim();
            if (curTok.isEmpty()) curTok = PairingSecretStore.get(this, "pair_token").trim();
            String curPid = PairingSecretStore.get(this, "bound_pair_id").trim();
            if (curPid.isEmpty()) curPid = PairingSecretStore.get(this, "pair_id").trim();
            String curBase = sp.getString("bound_base_url", sp.getString("base_url", "")).trim();
            if (curTok.isEmpty() && curPid.isEmpty() && curBase.isEmpty()) {
                return true;
            }
            Uri u = Uri.parse(candidateQrUrl.trim());
            String newTok = u.getQueryParameter("t");
            String newPid = u.getQueryParameter("pid");
            String newLan = u.getQueryParameter("lan");
            if (!curPid.isEmpty() && newPid != null && curPid.equals(newPid.trim())) return true;
            if (!curTok.isEmpty() && newTok != null && curTok.equals(newTok.trim())) return true;
            if (!curBase.isEmpty()) {
                String curHost = Uri.parse(curBase).getHost();
                String candHost = u.getHost();
                if ((candHost == null || "pair".equalsIgnoreCase(candHost)) && newLan != null) {
                    candHost = Uri.parse(newLan).getHost();
                }
                if (curHost != null && candHost != null && curHost.equalsIgnoreCase(candHost) && !"127.0.0.1".equals(curHost)) {
                    return true;
                }
            }
        } catch (Exception ignored) {
        }
        return false;
    }

    private void showBlockedByOneToOneLockDialog() {
        String lang = AppStrings.getLang(this);
        String title = "🔒 1-to-1 Device Lock Active";
        String msg = "Your phone is currently locked to an active PC/Laptop.\n\nSONU AI never connects to two computers simultaneously. Please tap 'Disconnect / Switch PC' and scan your current PC's QR code first before pairing a new computer.";
        String btnScan = "📷 Disconnect Current PC";
        String btnClose = "Close";
        if ("bn".equals(lang)) {
            title = "🔒 ১-টু-১ ডিভাইস লক চালু আছে";
            msg = "আপনার ফোনটি বর্তমানে একটি পিসি/ল্যাপটপের সাথে লক করা আছে।\n\nSONU AI একসাথে দুইটি কম্পিউটারে কানেক্ট হয় না। অন্য কম্পিউটারে কানেক্ট করার আগে অনুগ্রহ করে বর্তমান পিসির QR কোড স্ক্যান করে ডিসকানেক্ট করুন।";
            btnScan = "📷 বর্তমান পিসি ডিসকানেক্ট করুন";
            btnClose = "বন্ধ করুন";
        } else if ("hi".equals(lang)) {
            title = "🔒 1-to-1 डिवाइस लॉक सक्रिय";
            msg = "आपका फ़ोन अभी वर्तमान पीसी/लैपटॉप से लॉक है। नए कंप्यूटर से जोड़ने से पहले वर्तमान पीसी का QR स्कैन करके डिस्कनेक्ट करें।";
            btnScan = "📷 वर्तमान पीसी डिस्कनेक्ट करें";
            btnClose = "बंद करें";
        }
        new AlertDialog.Builder(this)
                .setTitle(title)
                .setMessage(msg)
                .setPositiveButton(btnScan, (d, w) -> showQrDisconnectSecurityDialog())
                .setNegativeButton(btnClose, null)
                .show();
    }

    private void showQrDisconnectSecurityDialog() {
        String lang = AppStrings.getLang(this);
        String owner = (SonuBridgeService.INSTANCE != null && !SonuBridgeService.INSTANCE.laptopName.isEmpty())
                ? SonuBridgeService.INSTANCE.laptopName
                : "Bound PC/Laptop";
        String title = "🔓 Disconnect from " + owner;
        String msg = "For your security, scan the QR code on your currently connected PC (" + owner + ") to verify & release the 1-to-1 lock.\n\nOnce disconnected, your camera will open so you can connect to another PC or Laptop.";
        String primaryQr = "📷 Scan Current PC QR";
        String offlineBtn = "⚡ PC Offline? Force Reset";
        String cancelBtn = "Cancel";
        if ("bn".equals(lang)) {
            title = "🔓 পিসি ডিসকানেক্ট ও ডিভাইস সুইচ (" + owner + ")";
            msg = "নিরাপত্তার জন্য আপনার বর্তমান সংযুক্ত পিসি (" + owner + ")-এর QR কোডটি স্ক্যান করে ডিসকানেক্ট নিশ্চিত করুন।\n\nডিসকানেক্ট সম্পন্ন হলেই আপনি আপনার অন্য কম্পিউটার বা ল্যাপটপের সাথে কানেক্ট করতে পারবেন।";
            primaryQr = "📷 বর্তমান পিসির QR স্ক্যান করুন";
            offlineBtn = "⚡ পিসি বন্ধ? ইমার্জেন্সি আনলক";
            cancelBtn = "বাতিল";
        } else if ("hi".equals(lang)) {
            title = "🔓 पीसी डिस्कनेक्ट (" + owner + ")";
            msg = "सुरक्षा के लिए अपने वर्तमान जुड़े पीसी (" + owner + ") का QR कोड स्कैन करके डिस्कनेक्ट करें। इसके बाद आप दूसरे लैपटॉप/कंप्यूटर से जुड़ सकते हैं।";
            primaryQr = "📷 वर्तमान पीसी QR स्कैन करें";
            offlineBtn = "⚡ पीसी बंद है? ऑफ़लाइन रीसेट";
            cancelBtn = "रद्द करें";
        }

        new AlertDialog.Builder(this)
                .setTitle(title)
                .setMessage(msg)
                .setPositiveButton(primaryQr, (d, w) -> launchUnbindQrScanner())
                .setNeutralButton(offlineBtn, (d, w) -> showEmergencyOfflineUnbindConfirm())
                .setNegativeButton(cancelBtn, null)
                .show();
    }

    private void launchUnbindQrScanner() {
        String lang = AppStrings.getLang(this);
        Intent qrIn = new Intent(this, QrScannerActivity.class);
        if ("bn".equals(lang)) {
            qrIn.putExtra("custom_title", "🔓 ডিসকানেক্ট করতে বর্তমান পিসির QR স্ক্যান করুন");
            qrIn.putExtra("custom_sub", "সঠিক QR যাচাই হলে বর্তমান পিসি আনলক হয়ে যাবে");
        } else if ("hi".equals(lang)) {
            qrIn.putExtra("custom_title", "🔓 डिस्कनेक्ट के लिए वर्तमान पीसी QR स्कैन करें");
            qrIn.putExtra("custom_sub", "सत्यापन के बाद फ़ोन दूसरे पीसी के लिए अनलॉक हो जाएगा");
        } else {
            qrIn.putExtra("custom_title", "🔓 Scan Current PC QR to Disconnect");
            qrIn.putExtra("custom_sub", "Point camera at your connected PC's QR code to unlock & switch");
        }
        startActivityForResult(qrIn, REQ_QR_UNBIND_VERIFY);
    }

    private void showEmergencyOfflineUnbindConfirm() {
        String lang = AppStrings.getLang(this);
        String t = "⚡ Emergency Offline Unbind";
        String m = "Use this ONLY if your previously connected PC/Laptop is powered off or unreachable. Confirm unbinding this phone?";
        String ok = "Yes, Unbind Now";
        String no = "Cancel";
        if ("bn".equals(lang)) {
            t = "⚡ ইমার্জেন্সি অফলাইন আনবাইন্ড";
            m = "যদি আপনার আগের পিসি বা ল্যাপটপটি এখন বন্ধ থাকে কেবল তখনই এটি ব্যবহার করুন। আপনি কি নিশ্চিতভাবে ডিসকানেক্ট করতে চান?";
            ok = "হ্যাঁ, ডিসকানেক্ট করুন";
            no = "না";
        } else if ("hi".equals(lang)) {
            t = "⚡ आपातकालीन ऑफ़लाइन अनबाइंड";
            m = "केवल तभी उपयोग करें जब पुराना पीसी बंद हो। क्या आप डिस्कनेक्ट करने के लिए निश्चित हैं?";
            ok = "हाँ, डिस्कनेक्ट करें";
            no = "नहीं";
        }
        new AlertDialog.Builder(this)
                .setTitle(t)
                .setMessage(m)
                .setPositiveButton(ok, (d, w) -> executeFullUnbindAndReturnToQrGate())
                .setNegativeButton(no, null)
                .show();
    }

    private void handleQrVerifiedUnbindScan(String scannedUrl) {
        if (matchesBoundPc(scannedUrl)) {
            vibrateGentle();
            executeFullUnbindAndReturnToQrGate();
        } else {
            String lang = AppStrings.getLang(this);
            String msg = "❌ QR Mismatch! That QR belongs to a different computer. Scan your currently bound PC's QR code to disconnect first.";
            if ("bn".equals(lang)) {
                msg = "❌ ভুল QR কোড! এটি অন্য কম্পিউটারের QR। আগে আপনার বর্তমান সংযুক্ত পিসির QR স্ক্যান করে ডিসকানেক্ট করুন।";
            } else if ("hi".equals(lang)) {
                msg = "❌ गलत QR कोड! पहले वर्तमान जुड़े पीसी का QR स्कैन करके डिस्कनेक्ट करें।";
            }
            Toast.makeText(this, msg, Toast.LENGTH_LONG).show();
        }
    }

    private void executeFullUnbindAndReturnToQrGate() {
        final SonuBridgeService s = SonuBridgeService.INSTANCE;
        if (s != null) {
            new Thread(() -> {
                try {
                    s.httpPostJson("/api/mobile/unbind", new JSONObject().put("device_id", s.deviceId));
                } catch (Exception ignored) {}
            }).start();
            s.setAgentMasterEnabled(false);
        }
        boolean pairingSecretsCleared = PairingSecretStore.clear(this);
        SharedPreferences sp = getSharedPreferences(AppStrings.PREFS_NAME, MODE_PRIVATE);
        sp.edit()
                .remove("base_url")
                .remove("lan_url")
                .remove("public_url")
                .remove("bound_base_url")
                .remove("extra_lan_urls")
                .putBoolean(AppStrings.KEY_QR_PAIRED, false)
                .apply();
        setIntent(new Intent());
        String unbindMessage = pairingSecretsCleared
                ? AppStrings.t(this, "unbind_done_toast")
                : "Pairing data could not be fully removed from secure storage. Please retry before sharing this device.";
        Toast.makeText(this, unbindMessage, Toast.LENGTH_LONG).show();
        renderOnboardingOrDashboard();
    }

    @Override
    protected void onDestroy() {
        if (CURRENT == this) CURRENT = null;
        alive = false;
        stopGateCamera();
        try {
            if (gateBarcodeScanner != null) gateBarcodeScanner.close();
            if (gateCamExecutor != null) gateCamExecutor.shutdown();
        } catch (Exception ignored) {
        }
        super.onDestroy();
    }
}
