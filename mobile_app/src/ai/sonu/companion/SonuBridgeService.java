package ai.sonu.companion;

import android.Manifest;
import android.app.ActivityOptions;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.content.pm.ServiceInfo;
import android.graphics.Bitmap;
import android.graphics.ImageFormat;
import android.graphics.PixelFormat;
import android.hardware.camera2.CameraCaptureSession;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraDevice;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.CaptureRequest;
import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
import android.media.AudioAttributes;
import android.media.AudioDeviceCallback;
import android.media.AudioDeviceInfo;
import android.media.AudioFocusRequest;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioRecord;
import android.media.AudioTrack;
import android.media.Image;
import android.media.ImageReader;
import android.media.MediaRecorder;
import android.media.audiofx.AcousticEchoCanceler;
import android.media.audiofx.AutomaticGainControl;
import android.media.audiofx.NoiseSuppressor;
import android.media.projection.MediaProjection;
import android.media.projection.MediaProjectionManager;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.net.wifi.WifiManager;
import android.os.BatteryManager;
import android.os.Build;
import android.os.Environment;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.IBinder;
import android.os.Looper;
import android.os.ParcelFileDescriptor;
import android.os.PowerManager;
import android.os.Process;
import android.os.SystemClock;
import android.provider.AlarmClock;
import android.provider.CalendarContract;
import android.provider.MediaStore;
import android.provider.Settings;
import android.util.Base64;
import android.util.DisplayMetrics;
import android.view.KeyEvent;
import android.view.Surface;

import androidx.core.app.NotificationCompat;
import androidx.core.app.ServiceCompat;
import androidx.core.content.ContextCompat;
import androidx.core.content.FileProvider;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.Socket;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.Enumeration;
import java.util.List;
import java.util.Locale;
import java.util.UUID;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorCompletionService;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

import okhttp3.ConnectionPool;
import okhttp3.Interceptor;
import okhttp3.MediaType;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.RequestBody;
import okhttp3.Response;
import okhttp3.WebSocket;
import okhttp3.WebSocketListener;
import okio.ByteString;

/**
 * SonuBridgeService — SonuAI cross-platform companion bridge.
 * Build and protocol version metadata are generated from the shared SonuAI version source.
 */
public class SonuBridgeService extends Service {
    public static volatile SonuBridgeService INSTANCE = null;
    private static final String CHANNEL_ID = "sonu_companion_channel";

    public volatile boolean running = false;
    public volatile boolean agentMasterEnabled = true;
    public volatile boolean connected = false;
    public volatile String laptopName = "";
    public volatile String baseUrl = "";
    public volatile String lanUrl = "";
    public volatile String publicUrl = "";
    public volatile String pairToken = "";
    public volatile String pairId = "";
    public volatile String secretKeyHex = "";
    public volatile String deviceId = "";
    public volatile String networkType = "wifi";
    public volatile String activeRouteLabel = "LAN";

    public volatile boolean micStreaming = false;
    public volatile boolean speakerStreaming = false;
    public volatile boolean prefPhoneReplyAudio = true;
    private volatile long audioStateSeq = 0L;
    public volatile boolean screenSharing = false;
    public volatile boolean videoRecording = false;
    public volatile boolean callYieldActive = false;
    private volatile boolean sonuOwnsCommMode = false;
    public volatile String cameraFacing = "off"; // "off" | "back" | "front"
    public volatile String audioRoute = "phone_speaker";
    public volatile String headsetName = "";
    public volatile String desktopVersion = BuildConfig.SONUAI_VERSION;
    public volatile boolean pcScreenEndpointMissing = false;
    public volatile String pcScreenError = "";
    public volatile byte[] latestWsPcScreenBytes = null;
    public volatile long latestWsPcScreenTs = 0L;
    public volatile long recentCongestionMs = 0L;
    private volatile long speakerPlayoutUntilMs = 0L;
    private volatile long totalSpeakerFramesWritten = 0L;
    private volatile long lastInstalledAppsSyncMs = 0L;
    private MediaRecorder activeVideoRecorder = null;
    private ParcelFileDescriptor activeVideoPfd = null;
    private HandlerThread videoRecThread = null;
    private Uri activeVideoGalleryUri = null;
    private String activeVideoDisplayPath = "";
    private volatile byte[] latestScreenJpeg = null;
    public volatile boolean weakNetworkDetected = false;
    public volatile int remoteApkVersionCode = BuildConfig.SONUAI_VERSION_CODE;
    public volatile double pcCpuPct = 0.0;
    public volatile double pcRamPct = 0.0;
    public volatile String activeTasksBadge = "";
    public volatile String serverQuickActionsJson = "[]";
    public volatile boolean forceImmediateFailover = false;
    public volatile boolean deviceLockedRejected = false;
    public volatile String deviceLockedOwner = "";
    public final CopyOnWriteArrayList<String> extraLanUrls = new CopyOnWriteArrayList<>();
    private boolean pendingMediaProjectionGrant = false;
    private WifiManager.WifiLock wifiHighPerfLock = null;
    private PowerManager.WakeLock voiceCpuWakeLock = null;
    private AudioFocusRequest activeAudioFocusReq = null;

    // Pro Customization Runtime Settings
    public volatile String prefAudioTarget = "auto_headset"; // auto_headset | bluetooth | wired | speaker
    public volatile String prefJitterMode = "auto";          // auto | low | smooth
    public volatile String prefMicBoost = "clear";           // std | clear | max
    public volatile String prefVisQuality = "balanced";      // saver | balanced | hd

    // Per-Socket-Attempt Auth & Nonce Interceptor (prevents false HTTP 401 when OkHttp retries!)
    private final Interceptor sonuAuthInterceptor = chain -> {
        Request orig = chain.request();
        if (!BridgeUrlPolicy.isAllowed(orig.url().toString())) {
            throw new IOException("SonuLink refuses non-private cleartext bridge URLs.");
        }
        Request.Builder rb = orig.newBuilder();
        rb.header("X-Sonu-Token", pairToken != null ? pairToken : "");
        if (deviceId != null && !deviceId.isEmpty()) {
            rb.header("X-Sonu-Device", deviceId);
        }
        if (pairId != null && !pairId.isEmpty()) {
            rb.header("X-Sonu-Pair-Id", pairId);
        }
        if (secretKeyHex != null && secretKeyHex.length() >= 32) {
            String cleanPath = orig.url().encodedPath();
            String[] sigParts = HybridEdgeCrypto.signRequest(secretKeyHex, cleanPath);
            if (sigParts != null) {
                rb.header("X-Sonu-Ts", sigParts[0]);
                rb.header("X-Sonu-Nonce", sigParts[1]);
                rb.header("X-Sonu-Sig", sigParts[2]);
            }
        }
        return chain.proceed(rb.build());
    };

    // General Control Client (DoH-resilient + per-attempt HMAC)
    private final OkHttpClient okClient = new OkHttpClient.Builder()
            .dns(SonuDnsResolver.INSTANCE)
            .addNetworkInterceptor(sonuAuthInterceptor)
            .connectionPool(new ConnectionPool(6, 2, TimeUnit.MINUTES))
            .connectTimeout(7000, TimeUnit.MILLISECONDS)
            .readTimeout(10000, TimeUnit.MILLISECONDS)
            .writeTimeout(10000, TimeUnit.MILLISECONDS)
            .retryOnConnectionFailure(true)
            .build();

    // Dedicated High-Priority HTTP Audio Fallback Client
    private final OkHttpClient audioOkClient = new OkHttpClient.Builder()
            .dns(SonuDnsResolver.INSTANCE)
            .addNetworkInterceptor(sonuAuthInterceptor)
            .connectionPool(new ConnectionPool(6, 3, TimeUnit.MINUTES))
            .connectTimeout(7000, TimeUnit.MILLISECONDS)
            .readTimeout(14000, TimeUnit.MILLISECONDS)
            .writeTimeout(10000, TimeUnit.MILLISECONDS)
            .retryOnConnectionFailure(true)
            .build();

    // Dedicated Full-Duplex WebSocket Voice Client (`readTimeout(0)` + `pingInterval(12s)` so OkHttp
    // NEVER kills active 4G/5G `wss://` voice sessions with premature 12s SocketTimeoutException!)
    private final OkHttpClient wsOkClient = new OkHttpClient.Builder()
            .dns(SonuDnsResolver.INSTANCE)
            .addNetworkInterceptor(sonuAuthInterceptor)
            .connectTimeout(9000, TimeUnit.MILLISECONDS)
            .readTimeout(0, TimeUnit.MILLISECONDS)
            .writeTimeout(12000, TimeUnit.MILLISECONDS)
            .pingInterval(12, TimeUnit.SECONDS)
            .retryOnConnectionFailure(true)
            .build();

    // Dedicated Low-Priority Live Screen Client (Isolated pool so screen frames NEVER block Voice!)
    private final OkHttpClient screenOkClient = new OkHttpClient.Builder()
            .dns(SonuDnsResolver.INSTANCE)
            .addNetworkInterceptor(sonuAuthInterceptor)
            .connectionPool(new ConnectionPool(2, 1, TimeUnit.MINUTES))
            .connectTimeout(2800, TimeUnit.MILLISECONDS)
            .readTimeout(3600, TimeUnit.MILLISECONDS)
            .writeTimeout(3000, TimeUnit.MILLISECONDS)
            .retryOnConnectionFailure(false)
            .build();

    private volatile WebSocket activeWebSocket = null;
    public volatile boolean wsConnected = false;
    private volatile long lastWsConnectAttemptMs = 0L;

    private AudioManager audioManager;
    private AudioDeviceCallback audioDeviceCallback;
    private ConnectivityManager.NetworkCallback networkCallback;
    private volatile AudioDeviceInfo preferredInputDevice = null;
    private volatile AudioDeviceInfo preferredOutputDevice = null;
    private volatile AudioRecord activeAudioRecord = null;
    private volatile AudioTrack activeAudioTrack = null;

    private Thread controlThread;
    private Thread micCaptureThread;
    private Thread micUploadThread;
    private Thread speakerFetchThread;
    private Thread speakerPlayoutThread;
    private final AtomicInteger micStreamGeneration = new AtomicInteger(0);
    private final AtomicInteger speakerStreamGeneration = new AtomicInteger(0);

    // Zero-Drop Lock-Free Mic & Jitter-Buffered Speaker Queues
    private final ConcurrentLinkedQueue<byte[]> micSendQueue = new ConcurrentLinkedQueue<>();
    private final AtomicInteger micQueuedChunks = new AtomicInteger(0);
    private final Object micWakeLock = new Object();

    private final LinkedBlockingQueue<byte[]> speakerJitterQueue = new LinkedBlockingQueue<>(2048);
    private final Object speakerQueueLock = new Object();
    private final AtomicInteger queuedSpeakerBytes = new AtomicInteger(0);
    private volatile int lastSeenClearSeq = -1;

    private HandlerThread bgThread;
    private Handler bgHandler;

    private CameraDevice activeCamera;
    private CameraCaptureSession cameraSession;
    private ImageReader cameraReader;
    private long lastCamFrameSentMs = 0L;

    private MediaProjection mediaProjection;
    private VirtualDisplay virtualDisplay;
    private ImageReader screenReader;
    private long lastScreenFrameSentMs = 0L;

    @Override
    public void onCreate() {
        super.onCreate();
        INSTANCE = this;
        boolean pairingSecretsReady = PairingSecretStore.migrateLegacyCredentials(this);
        audioManager = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
        bgThread = new HandlerThread("SonuMediaThread");
        bgThread.start();
        bgHandler = new Handler(bgThread.getLooper());

        SharedPreferences sp = getSharedPreferences("sonu_prefs", MODE_PRIVATE);
        // Every process start is fail-closed: no previous in-memory stream survives
        // a service restart, so publish a newer explicit OFF epoch to reject late packets.
        audioStateSeq = Math.max(0L, sp.getLong("audio_state_seq", 0L));
        bumpAudioStateSequence();
        deviceId = sp.getString("device_id", "");
        if (deviceId.isEmpty()) {
            deviceId = "and-" + UUID.randomUUID().toString().substring(0, 8);
            sp.edit().putString("device_id", deviceId).apply();
        }
        baseUrl = sp.getString("base_url", "");
        lanUrl = sp.getString("lan_url", "");
        publicUrl = sp.getString("public_url", "");
        PairingSecretStore.clearLegacyPairingUrl(this);
        if (pairingSecretsReady) {
            pairToken = PairingSecretStore.get(this, "pair_token");
            pairId = PairingSecretStore.get(this, "pair_id");
            secretKeyHex = PairingSecretStore.get(this, "secret_key_hex");
        } else {
            pairToken = "";
            pairId = "";
            secretKeyHex = "";
        }
        String savedExtraLans = sp.getString("extra_lan_urls", "");
        if (!savedExtraLans.isEmpty()) {
            for (String item : savedExtraLans.split(",")) {
                String tr = item.trim();
                if (!tr.isEmpty() && !extraLanUrls.contains(tr)) extraLanUrls.add(tr);
            }
        }
        agentMasterEnabled = AppStrings.isAgentMasterOn(this);

        reloadCustomizationPrefs();
        setupHeadphoneAutoRouting();
        setupNetworkSwitchCallback();
        acquireWifiKeepAliveLock();
    }

    private void acquireWifiKeepAliveLock() {
        try {
            WifiManager wm = (WifiManager) getApplicationContext().getSystemService(Context.WIFI_SERVICE);
            if (wm != null && wifiHighPerfLock == null) {
                int lockMode = Build.VERSION.SDK_INT >= 29
                        ? WifiManager.WIFI_MODE_FULL_LOW_LATENCY
                        : WifiManager.WIFI_MODE_FULL_HIGH_PERF;
                wifiHighPerfLock = wm.createWifiLock(lockMode, "SonuAI:LowLatencyVoice");
                wifiHighPerfLock.setReferenceCounted(false);
                wifiHighPerfLock.acquire();
            }
        } catch (Exception ignored) {
        }
    }

    /**
     * Detect whether the user is currently in a regular cellular call OR a 3rd-party VoIP/Video call
     * (WhatsApp, Messenger, Telegram, Zoom, Meet) using permissionless `AudioManager.getMode()`.
     * While true, SONU AI strictly yields audio hardware so calls & video calls are NEVER interrupted!
     */
    public boolean isExternalCallActive() {
        try {
            if (audioManager != null) {
                int mode = audioManager.getMode();
                if (mode == AudioManager.MODE_IN_CALL || mode == AudioManager.MODE_RINGTONE) {
                    callYieldActive = true;
                    return true;
                }
                if (mode == AudioManager.MODE_IN_COMMUNICATION && !sonuOwnsCommMode) {
                    callYieldActive = true;
                    return true;
                }
            }
        } catch (Exception ignored) {
        }
        callYieldActive = false;
        return false;
    }

    private synchronized void updateVoiceWakeAndFocusLocks() {
        boolean voiceActive = running && agentMasterEnabled && (micStreaming || speakerStreaming);
        try {
            if (voiceActive) {
                if (voiceCpuWakeLock == null) {
                    PowerManager pm = (PowerManager) getSystemService(Context.POWER_SERVICE);
                    if (pm != null) {
                        voiceCpuWakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "SonuAI:VoiceCpuLock");
                        voiceCpuWakeLock.setReferenceCounted(false);
                    }
                }
                if (voiceCpuWakeLock != null && !voiceCpuWakeLock.isHeld()) {
                    voiceCpuWakeLock.acquire(4 * 60 * 60 * 1000L);
                }
                // Zero-Interference Coexistence:
                // Intentionally DO NOT request `AUDIOFOCUS_GAIN` (`AudioFocusRequest` kept null)
                // so Spotify, YouTube, TikTok, Reels, Games, and Music NEVER pause while SONU AI
                // is open in foreground or running in background!
                if (audioManager != null && Build.VERSION.SDK_INT >= 26 && activeAudioFocusReq != null) {
                    audioManager.abandonAudioFocusRequest(activeAudioFocusReq);
                    activeAudioFocusReq = null;
                }
            } else {
                if (voiceCpuWakeLock != null && voiceCpuWakeLock.isHeld()) {
                    voiceCpuWakeLock.release();
                }
                if (audioManager != null && Build.VERSION.SDK_INT >= 26 && activeAudioFocusReq != null) {
                    audioManager.abandonAudioFocusRequest(activeAudioFocusReq);
                    activeAudioFocusReq = null;
                }
            }
        } catch (Exception ignored) {
        }
    }

    public void notifyUiChanged() {
        // Trigger fast telemetry sync when Accessibility state or permissions update
        forceImmediateFailover = false;
    }

    private synchronized void bumpAudioStateSequence() {
        if (audioStateSeq < Long.MAX_VALUE) audioStateSeq++;
        getSharedPreferences("sonu_prefs", MODE_PRIVATE).edit()
                .putLong("audio_state_seq", audioStateSeq)
                .apply();
    }

    private void publishAudioStateAsync() {
        Handler handler = bgHandler;
        if (handler == null) return;
        handler.post(() -> {
            try {
                JSONObject telemetry = buildTelemetryJson();
                telemetry.put("type", "telemetry");
                WebSocket ws = activeWebSocket;
                if (wsConnected && ws != null && ws.send(telemetry.toString())) return;
                if (baseUrl != null && !baseUrl.isEmpty()) {
                    httpPostJson("/api/mobile/telemetry", telemetry);
                }
            } catch (Exception ignored) {}
        });
    }

    public synchronized void reloadCustomizationPrefs() {
        SharedPreferences sp = getSharedPreferences("sonu_prefs", MODE_PRIVATE);
        prefAudioTarget = sp.getString("pref_audio_target", "auto_headset");
        prefPhoneReplyAudio = sp.getBoolean("pref_phone_reply_audio", true);
        prefJitterMode = sp.getString("pref_jitter_mode", "auto");
        prefMicBoost = sp.getString("pref_mic_boost", "clear");
        prefVisQuality = sp.getString("pref_vis_quality", "balanced");
        // Older builds defaulted this hidden option to true and could re-enable
        // speaker output on a delayed packet or reconnect. Disable the legacy key.
        if (sp.getBoolean("pref_auto_voice", false)) {
            sp.edit().putBoolean("pref_auto_voice", false).apply();
        }
        if (agentMasterEnabled) {
            refreshAudioRoute(prefAudioTarget);
        }
    }

    /**
     * Master Top Power Button handler: immediately stops ALL streams, camera, screen-share,
     * and network polling when turned OFF, or cleanly restarts everything when turned ON!
     */
    public synchronized void setAgentMasterEnabled(boolean enable) {
        AppStrings.setAgentMasterOn(this, enable);
        agentMasterEnabled = enable;
        if (!enable) {
            closeActiveWebSocket();
            setMicStreaming(false);
            setSpeakerStreaming(false);
            stopCameraInternal();
            cameraFacing = "off";
            stopScreenShare();
            connected = false;
            running = false;
            try {
                if (audioManager != null) {
                    audioManager.setSpeakerphoneOn(false);
                    audioManager.setMode(AudioManager.MODE_NORMAL);
                }
            } catch (Exception ignored) {
            }
            try {
                stopForeground(true);
            } catch (Exception ignored) {
            }
            stopSelf();
        } else {
            forceImmediateFailover = true;
            if (!running) {
                running = true;
                startControlLoop();
            }
            startForegroundWithNotification(AppStrings.t(this, "notif_ready"));
        }
    }

    private void setupNetworkSwitchCallback() {
        try {
            ConnectivityManager cm = (ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE);
            if (cm == null) return;
            networkCallback = new ConnectivityManager.NetworkCallback() {
                @Override
                public void onAvailable(Network network) {
                    String prev = networkType;
                    refreshNetworkType();
                    // Never tear down an already-healthy live WebSocket voice stream on spurious network callbacks!
                    if (!connected || !wsConnected || !prev.equals(networkType)) {
                        forceImmediateFailover = true;
                    }
                }

                @Override
                public void onCapabilitiesChanged(Network network, NetworkCapabilities caps) {
                    String prev = networkType;
                    refreshNetworkType();
                    if (!prev.equals(networkType)) {
                        forceImmediateFailover = true;
                    }
                }

                @Override
                public void onLost(Network network) {
                    refreshNetworkType();
                    forceImmediateFailover = true;
                }
            };
            cm.registerDefaultNetworkCallback(networkCallback);
        } catch (Exception ignored) {
        }
    }

    public void triggerImmediateReconnect() {
        if (!agentMasterEnabled) return;
        forceImmediateFailover = true;
        connected = false;
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && "STOP_MASTER".equals(intent.getAction())) {
            setAgentMasterEnabled(false);
            return START_NOT_STICKY;
        }
        if (!AppStrings.isAgentMasterOn(this)) {
            agentMasterEnabled = false;
            stopSelf();
            return START_NOT_STICKY;
        }
        agentMasterEnabled = true;
        reloadCustomizationPrefs();
        startForegroundWithNotification(AppStrings.t(this, "notif_ready"));

        if (intent != null) {
            String u = intent.getStringExtra("base_url");
            String t = intent.getStringExtra("pair_token");
            String pid = intent.getStringExtra("pair_id");
            String khex = intent.getStringExtra("secret_key_hex");
            String lurl = intent.getStringExtra("lan_url");
            String purl = intent.getStringExtra("public_url");
            String extraLansCsv = intent.getStringExtra("extra_lan_urls");
            if (extraLansCsv != null && !extraLansCsv.isEmpty()) {
                for (String item : extraLansCsv.split(",")) {
                    String tr = item.trim();
                    if (!tr.isEmpty() && !extraLanUrls.contains(tr)) extraLanUrls.add(tr);
                }
            }
            if (u != null && !u.isEmpty()) {
                baseUrl = u;
                pairToken = t != null ? t : pairToken;
                if (pid != null && !pid.isEmpty()) pairId = pid;
                if (khex != null && !khex.isEmpty()) secretKeyHex = khex;
                if (lurl != null && !lurl.isEmpty()) lanUrl = lurl;
                else if (u.startsWith("http://")) lanUrl = u;
                if (purl != null && !purl.isEmpty()) publicUrl = purl;
                else if (u.startsWith("https://")) publicUrl = u;
                closeActiveWebSocket();
                boolean secretsSaved = PairingSecretStore.put(this, "pair_token", pairToken)
                        && PairingSecretStore.put(this, "pair_id", pairId)
                        && PairingSecretStore.put(this, "secret_key_hex", secretKeyHex);
                if (!secretsSaved) {
                    PairingSecretStore.clear(this);
                    pairToken = "";
                    pairId = "";
                    secretKeyHex = "";
                    stopSelf();
                    return START_NOT_STICKY;
                }
                getSharedPreferences("sonu_prefs", MODE_PRIVATE).edit()
                        .putString("base_url", baseUrl)
                        .putString("lan_url", lanUrl)
                        .putString("public_url", publicUrl)
                        .putString("extra_lan_urls", joinExtraLanUrls())
                        .remove("last_pair_raw")
                        .apply();
                forceImmediateFailover = true;
            }
            if (intent.getBooleanExtra("force_reconnect", false)) {
                forceImmediateFailover = true;
            }
            if (intent.hasExtra("mp_result_code") && intent.hasExtra("mp_data")) {
                int rc = intent.getIntExtra("mp_result_code", 0);
                Intent mpData = intent.getParcelableExtra("mp_data");
                if (mpData != null) {
                    startMediaProjectionCapture(rc, mpData);
                }
            }
        }
        if (!running) {
            running = true;
            startControlLoop();
        }
        return START_STICKY;
    }

    private int computeSafeForegroundType() {
        if (Build.VERSION.SDK_INT < 29) return 0;
        int mask = ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC;
        if (micStreaming && ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
            mask |= ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE;
        }
        if (!"off".equals(cameraFacing) && ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            mask |= ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA;
        }
        if ((screenSharing || pendingMediaProjectionGrant) && Build.VERSION.SDK_INT >= 29) {
            mask |= ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION;
        }
        return mask;
    }

    public void updateLocalizedNotification() {
        if (!running || !agentMasterEnabled) return;
        String txt = micStreaming
                ? AppStrings.t(this, "notif_voice_live")
                : (connected ? AppStrings.t(this, "notif_connected") : AppStrings.t(this, "notif_ready"));
        startForegroundWithNotification(txt);
    }

    private void startForegroundWithNotification(String text) {
        NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm != null && Build.VERSION.SDK_INT >= 26) {
            NotificationChannel ch = new NotificationChannel(
                    CHANNEL_ID, "SONU AI", NotificationManager.IMPORTANCE_LOW);
            nm.createNotificationChannel(ch);
        }
        Intent openIntent = new Intent(this, MainActivity.class);
        int piFlags = Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_IMMUTABLE : 0;
        PendingIntent pi = PendingIntent.getActivity(this, 0, openIntent, piFlags);
        int iconRes = getResources().getIdentifier("ic_launcher_round", "mipmap", getPackageName());
        if (iconRes == 0) iconRes = android.R.drawable.stat_sys_headset;
        Notification notif = new Notification.Builder(this, CHANNEL_ID)
                .setContentTitle("SONU AI")
                .setContentText(text)
                .setSmallIcon(iconRes)
                .setContentIntent(pi)
                .setOngoing(true)
                .build();
        try {
            ServiceCompat.startForeground(this, 1001, notif, computeSafeForegroundType());
        } catch (Exception e) {
            if (Build.VERSION.SDK_INT >= 29) {
                ServiceCompat.startForeground(this, 1001, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
            } else {
                startForeground(1001, notif);
            }
        }
    }

    // ------------------------------------------------------------------
    // Wired Headphones & Bluetooth Earbuds Auto-Detection + Custom Target
    // ------------------------------------------------------------------
    private void setupHeadphoneAutoRouting() {
        refreshAudioRoute(prefAudioTarget);
        audioDeviceCallback = new AudioDeviceCallback() {
            @Override
            public void onAudioDevicesAdded(AudioDeviceInfo[] addedDevices) {
                refreshAudioRoute(prefAudioTarget);
            }

            @Override
            public void onAudioDevicesRemoved(AudioDeviceInfo[] removedDevices) {
                refreshAudioRoute(prefAudioTarget);
            }
        };
        if (audioManager != null) {
            audioManager.registerAudioDeviceCallback(audioDeviceCallback, new Handler(Looper.getMainLooper()));
        }
    }

    public synchronized void refreshAudioRoute(String preference) {
        if (audioManager == null) return;
        String pref = (preference == null || preference.isEmpty()) ? prefAudioTarget : preference.toLowerCase();
        AudioDeviceInfo btOut = null;
        AudioDeviceInfo wiredOut = null;
        AudioDeviceInfo btIn = null;
        AudioDeviceInfo wiredIn = null;

        AudioDeviceInfo[] outs = audioManager.getDevices(AudioManager.GET_DEVICES_OUTPUTS);
        for (AudioDeviceInfo d : outs) {
            int tp = d.getType();
            if (tp == AudioDeviceInfo.TYPE_BLUETOOTH_SCO
                    || tp == AudioDeviceInfo.TYPE_BLUETOOTH_A2DP
                    || tp == 26 /* TYPE_BLE_HEADSET */
                    || tp == 27 /* TYPE_BLE_SPEAKER */) {
                if (btOut == null || tp == AudioDeviceInfo.TYPE_BLUETOOTH_SCO || tp == 26) {
                    btOut = d;
                }
            } else if (tp == AudioDeviceInfo.TYPE_WIRED_HEADSET
                    || tp == AudioDeviceInfo.TYPE_WIRED_HEADPHONES
                    || tp == AudioDeviceInfo.TYPE_USB_HEADSET
                    || tp == AudioDeviceInfo.TYPE_USB_DEVICE) {
                wiredOut = d;
            }
        }

        AudioDeviceInfo[] ins = audioManager.getDevices(AudioManager.GET_DEVICES_INPUTS);
        for (AudioDeviceInfo d : ins) {
            int tp = d.getType();
            if (tp == AudioDeviceInfo.TYPE_BLUETOOTH_SCO || tp == 26) {
                btIn = d;
            } else if (tp == AudioDeviceInfo.TYPE_WIRED_HEADSET
                    || tp == AudioDeviceInfo.TYPE_USB_HEADSET
                    || tp == AudioDeviceInfo.TYPE_USB_DEVICE) {
                wiredIn = d;
            }
        }

        boolean externalCall = isExternalCallActive();
        boolean musicPlayingNow = audioManager.isMusicActive();

        try {
            if (externalCall) {
                // Never touch audio mode or Bluetooth routing during an active cellular or VoIP call!
                preferredOutputDevice = null;
                preferredInputDevice = null;
                return;
            }
            if (!"speaker".equals(pref) && ("bluetooth".equals(pref) || "auto_headset".equals(pref)) && btOut != null) {
                preferredOutputDevice = btOut;
                preferredInputDevice = btIn;
                audioRoute = "bluetooth_headset";
                CharSequence pn = btOut.getProductName();
                headsetName = pn != null ? pn.toString() : "Bluetooth Headset";
                // Only switch Bluetooth to SCO voice-comm when Mic is explicitly ON and music isn't playing,
                // so Bluetooth stereo A2DP music (Spotify/YouTube) NEVER degrades or pauses!
                if (micStreaming && !musicPlayingNow) {
                    sonuOwnsCommMode = true;
                    audioManager.setMode(AudioManager.MODE_IN_COMMUNICATION);
                    if (Build.VERSION.SDK_INT >= 31) {
                        audioManager.setCommunicationDevice(btOut);
                    } else {
                        audioManager.startBluetoothSco();
                        audioManager.setBluetoothScoOn(true);
                    }
                    audioManager.setSpeakerphoneOn(false);
                } else if (sonuOwnsCommMode) {
                    sonuOwnsCommMode = false;
                    if (Build.VERSION.SDK_INT >= 31) {
                        audioManager.clearCommunicationDevice();
                    } else {
                        audioManager.stopBluetoothSco();
                        audioManager.setBluetoothScoOn(false);
                    }
                    audioManager.setMode(AudioManager.MODE_NORMAL);
                }
                applyLiveStreamPreferredDevices();
                return;
            }
            if (!"speaker".equals(pref) && ("wired".equals(pref) || "auto_headset".equals(pref)) && wiredOut != null) {
                preferredOutputDevice = wiredOut;
                preferredInputDevice = wiredIn;
                audioRoute = "wired_headset";
                CharSequence pn = wiredOut.getProductName();
                headsetName = pn != null ? pn.toString() : "Wired Headphones";
                if (sonuOwnsCommMode) {
                    sonuOwnsCommMode = false;
                    if (Build.VERSION.SDK_INT >= 31) {
                        audioManager.clearCommunicationDevice();
                    } else {
                        audioManager.stopBluetoothSco();
                        audioManager.setBluetoothScoOn(false);
                    }
                    audioManager.setMode(AudioManager.MODE_NORMAL);
                }
                audioManager.setSpeakerphoneOn(false);
                applyLiveStreamPreferredDevices();
                return;
            }
            // Phone Loudspeaker — use MODE_NORMAL + USAGE_MEDIA so Qualcomm/MediaTek VoIP NLP
            // NEVER chops/mutes Sonu's voice AND background music/calls are never hijacked!
            preferredOutputDevice = null;
            preferredInputDevice = null;
            if (sonuOwnsCommMode) {
                sonuOwnsCommMode = false;
                if (Build.VERSION.SDK_INT >= 31) {
                    audioManager.clearCommunicationDevice();
                } else {
                    audioManager.stopBluetoothSco();
                    audioManager.setBluetoothScoOn(false);
                }
                audioManager.setMode(AudioManager.MODE_NORMAL);
            }
            audioManager.setSpeakerphoneOn(false);
            audioRoute = "phone_speaker";
            headsetName = "";
            applyLiveStreamPreferredDevices();
        } catch (Exception ignored) {
        }
    }

    private void applyLiveStreamPreferredDevices() {
        try {
            AudioRecord rec = activeAudioRecord;
            if (rec != null) rec.setPreferredDevice(preferredInputDevice);
        } catch (Exception ignored) {}
        try {
            AudioTrack trk = activeAudioTrack;
            if (trk != null) trk.setPreferredDevice(preferredOutputDevice);
        } catch (Exception ignored) {}
    }

    // ------------------------------------------------------------------
    // v2.5.0 Zero-Stutter Producer-Consumer 16kHz Mic & Long-Poll 24kHz Speaker
    // ------------------------------------------------------------------
    public synchronized void setMicStreaming(boolean enable) {
        if (!agentMasterEnabled && enable) return;
        if (enable == micStreaming) return;
        micStreaming = enable;
        bumpAudioStateSequence();
        int generation = micStreamGeneration.incrementAndGet();
        if (running && agentMasterEnabled) {
            updateLocalizedNotification();
        }
        if (enable) {
            micSendQueue.clear();
            micQueuedChunks.set(0);
            // A user-started phone voice session includes an audible Sonu reply
            // by default. The speaker button remains an explicit, persistent OFF override.
            if (prefPhoneReplyAudio && !speakerStreaming) {
                setSpeakerStreaming(true);
            }
            refreshAudioRoute(prefAudioTarget);
            updateVoiceWakeAndFocusLocks();
            ensureWebSocketConnected();
            publishAudioStateAsync();
            micCaptureThread = new Thread(() -> runMicCaptureLoop(generation), "SonuMicCapture");
            micUploadThread = new Thread(() -> runMicUploadLoop(generation), "SonuMicUpload");
            micCaptureThread.start();
            micUploadThread.start();
        } else {
            micSendQueue.clear();
            micQueuedChunks.set(0);
            AudioRecord rec = activeAudioRecord;
            if (rec != null) {
                try { rec.stop(); } catch (Exception ignored) {}
            }
            synchronized (micWakeLock) {
                micWakeLock.notifyAll();
            }
            refreshAudioRoute(prefAudioTarget);
            updateVoiceWakeAndFocusLocks();
            publishAudioStateAsync();
        }
    }

    private float currentMicBoostFactor() {
        if ("std".equals(prefMicBoost)) return 1.0f;
        if ("max".equals(prefMicBoost)) return 1.55f;
        return 1.25f; // "clear" default (prevents triple-gain clipping when paired with PC soft knee!)
    }

    private static void applyPcm16ClarityGain(byte[] pcm, int byteLen, float gain) {
        if (gain <= 1.02f || byteLen < 2) return;
        for (int i = 0; i + 1 < byteLen; i += 2) {
            short sample = (short) ((pcm[i] & 0xFF) | (pcm[i + 1] << 8));
            int boosted = Math.round(sample * gain);
            // Soft-knee compression above +/-22,000 so loud human speech NEVER hard-clips!
            if (boosted > 22000) {
                boosted = Math.min(32700, 22000 + (boosted - 22000) / 3);
            } else if (boosted < -22000) {
                boosted = Math.max(-32700, -22000 + (boosted + 22000) / 3);
            }
            pcm[i] = (byte) (boosted & 0xFF);
            pcm[i + 1] = (byte) ((boosted >> 8) & 0xFF);
        }
    }

    private static double computePcm16Rms(byte[] pcm, int byteLen) {
        int samples = byteLen / 2;
        if (samples <= 0) return 0.0;
        long sumSq = 0L;
        for (int i = 0; i + 1 < byteLen; i += 2) {
            short s = (short) ((pcm[i] & 0xFF) | (pcm[i + 1] << 8));
            sumSq += (long) s * (long) s;
        }
        return Math.sqrt((double) sumSq / (double) samples);
    }

    private synchronized void stopMicStreamIfCurrent(int generation) {
        if (generation != micStreamGeneration.get()) return;
        if (micStreaming) {
            micStreaming = false;
            bumpAudioStateSequence();
        }
        micStreamGeneration.incrementAndGet();
        micSendQueue.clear();
        micQueuedChunks.set(0);
        if (running && agentMasterEnabled) updateLocalizedNotification();
        updateVoiceWakeAndFocusLocks();
        publishAudioStateAsync();
    }

    private void runMicCaptureLoop(int generation) {
        try {
            Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_AUDIO);
        } catch (Exception ignored) {}

        final int sr = 16000;
        int minBuf = AudioRecord.getMinBufferSize(
                sr, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
        // 1.0 full second hardware ring buffer -> zero sample drops even under heavy CPU/4G load!
        int bufSize = Math.max(minBuf * 4, 32000);
        AudioRecord rec = null;
        try {
            rec = new AudioRecord(
                    MediaRecorder.AudioSource.VOICE_COMMUNICATION,
                    sr,
                    AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT,
                    bufSize);
            if (rec.getState() != AudioRecord.STATE_INITIALIZED) {
                stopMicStreamIfCurrent(generation);
                return;
            }
            activeAudioRecord = rec;
            if (preferredInputDevice != null) {
                try { rec.setPreferredDevice(preferredInputDevice); } catch (Exception ignored) {}
            }
            int sid = rec.getAudioSessionId();
            if (AcousticEchoCanceler.isAvailable()) {
                AcousticEchoCanceler aec = AcousticEchoCanceler.create(sid);
                if (aec != null) aec.setEnabled(true);
            }
            if (NoiseSuppressor.isAvailable()) {
                NoiseSuppressor ns = NoiseSuppressor.create(sid);
                if (ns != null) ns.setEnabled(true);
            }
            if (AutomaticGainControl.isAvailable()) {
                AutomaticGainControl agc = AutomaticGainControl.create(sid);
                if (agc != null) agc.setEnabled(true);
            }
            rec.startRecording();
            byte[] frame = new byte[1600]; // 50ms @ 16kHz PCM16
            int humanBargeStreak = 0;
            while (running && agentMasterEnabled && micStreaming
                    && generation == micStreamGeneration.get()) {
                if (isExternalCallActive()) {
                    // Yield 100% cleanly during regular phone calls or WhatsApp/Messenger calls!
                    Thread.sleep(280);
                    continue;
                }
                int n = rec.read(frame, 0, frame.length);
                if (generation != micStreamGeneration.get() || !micStreaming) break;
                if (n > 0) {
                    byte[] copy = new byte[n];
                    System.arraycopy(frame, 0, copy, 0, n);

                    long nowMs = System.currentTimeMillis();
                    long remPlayMs = getRemainingSpeakerPlayoutMs();
                    boolean spkActiveOrTail = speakerStreaming
                            && (remPlayMs > 0L || nowMs < (speakerPlayoutUntilMs + 200L));

                    // Hardware Playhead + Pure Digital Zero-Mute Shield:
                    // On `phone_speaker` (loudspeaker 2 cm from mic), strictly transmit pure digital
                    // zeros while Sonu's voice + 820ms room reverb + 200ms ring-buffer drain is active
                    // so Sonu NEVER hears, interrupts, or replies to her own voice!
                    // On `bluetooth_headset` / `wired_headset` (acoustically isolated), allow natural
                    // sustained human barge-in (>= 4 frames above 2600 RMS) while zeroing frames < 4.
                    if (spkActiveOrTail) {
                        if ("phone_speaker".equals(audioRoute)) {
                            humanBargeStreak = 0;
                            Arrays.fill(copy, 0, n, (byte) 0);
                        } else {
                            double rawRms = computePcm16Rms(copy, n);
                            if (rawRms >= 2600.0) {
                                humanBargeStreak++;
                            } else {
                                humanBargeStreak = 0;
                            }
                            if (humanBargeStreak < 4) {
                                Arrays.fill(copy, 0, n, (byte) 0);
                            } else {
                                applyPcm16ClarityGain(copy, n, 1.05f);
                            }
                        }
                    } else {
                        humanBargeStreak = 0;
                        applyPcm16ClarityGain(copy, n, currentMicBoostFactor());
                    }

                    // Bound queue to ~3.0s (60 x 50ms) so stale audio never builds up if offline
                    while (micQueuedChunks.get() >= 60) {
                        if (micSendQueue.poll() != null) {
                            micQueuedChunks.decrementAndGet();
                        } else {
                            break;
                        }
                    }
                    micSendQueue.offer(copy);
                    micQueuedChunks.incrementAndGet();
                    synchronized (micWakeLock) {
                        micWakeLock.notifyAll();
                    }
                }
            }
        } catch (Exception ignored) {
        } finally {
            if (activeAudioRecord == rec) activeAudioRecord = null;
            stopMicStreamIfCurrent(generation);
            synchronized (micWakeLock) {
                micWakeLock.notifyAll();
            }
            if (rec != null) {
                try { rec.stop(); } catch (Exception ignored) {}
                try { rec.release(); } catch (Exception ignored) {}
            }
        }
    }

    private void runMicUploadLoop(int generation) {
        ByteArrayOutputStream batchBos = new ByteArrayOutputStream(16384);
        while (running && agentMasterEnabled && micStreaming
                && generation == micStreamGeneration.get()) {
            try {
                if (baseUrl.isEmpty() || !connected) {
                    Thread.sleep(100);
                    continue;
                }
                WebSocket curWs = activeWebSocket;
                boolean wsReady = wsConnected && curWs != null;
                if (!wsReady) {
                    ensureWebSocketConnected();
                    curWs = activeWebSocket;
                    wsReady = wsConnected && curWs != null;
                }
                long wsBacklog = (wsReady && curWs != null) ? curWs.queueSize() : 0L;
                weakNetworkDetected = wsBacklog > 32768L;
                if (wsBacklog > 32768L) {
                    recentCongestionMs = System.currentTimeMillis();
                }

                // Only recycle WebSocket if TCP socket is genuinely wedged (>96KB = 3+ seconds unsent)
                if (wsReady && wsBacklog > 96000L) {
                    closeActiveWebSocket();
                    ensureWebSocketConnected();
                    wsReady = false;
                }

                boolean overWan = baseUrl.startsWith("https://") || "4g_5g".equals(networkType);
                int minBatchBytes = wsReady ? 2400 : (overWan ? 4800 : 3200);
                int maxBatchBytes = wsReady ? 4800 : (overWan ? 9600 : 6400);

                synchronized (micWakeLock) {
                    if (micSendQueue.isEmpty() && micStreaming) {
                        micWakeLock.wait(45);
                    }
                }
                if (!wsReady && overWan && micQueuedChunks.get() > 0 && micQueuedChunks.get() < 3) {
                    Thread.sleep(25);
                }

                batchBos.reset();
                while (batchBos.size() < maxBatchBytes) {
                    byte[] pkt = micSendQueue.poll();
                    if (pkt == null) break;
                    micQueuedChunks.decrementAndGet();
                    batchBos.write(pkt, 0, pkt.length);
                    if ((wsReady || !overWan) && batchBos.size() >= minBatchBytes) break;
                }

                if (batchBos.size() > 0) {
                    if (!micStreaming || generation != micStreamGeneration.get()) break;
                    byte[] payload = batchBos.toByteArray();
                    WebSocket ws = activeWebSocket;
                    if (wsConnected && ws != null && ws.queueSize() < 80000L) {
                        byte[] wsPkt = new byte[payload.length + 1];
                        wsPkt[0] = 0x01; // Binary opcode 0x01 = 16kHz Mic PCM16
                        System.arraycopy(payload, 0, wsPkt, 1, payload.length);
                        if (ws.send(ByteString.of(wsPkt))) {
                            continue;
                        }
                    }
                    String b64 = Base64.encodeToString(payload, Base64.NO_WRAP);
                    JSONObject body = new JSONObject();
                    body.put("device_id", deviceId);
                    body.put("pcm_b64", b64);
                    body.put("sample_rate", 16000);
                    body.put("audio_route", audioRoute);
                    httpPostAudioJson("/api/mobile/mic_pcm", body);
                }
            } catch (Exception ignored) {
            }
        }
    }

    /** Persist the user's explicit speaker control so mic restarts respect a deliberate OFF. */
    public synchronized void setSpeakerStreamingByUser(boolean enable) {
        prefPhoneReplyAudio = enable;
        getSharedPreferences("sonu_prefs", MODE_PRIVATE).edit()
                .putBoolean("pref_phone_reply_audio", enable)
                .apply();
        setSpeakerStreaming(enable);
    }

    public synchronized void setSpeakerStreaming(boolean enable) {
        if (!agentMasterEnabled && enable) return;
        if (enable == speakerStreaming) return;
        speakerStreaming = enable;
        bumpAudioStateSequence();
        int generation = speakerStreamGeneration.incrementAndGet();
        clearSpeakerJitterQueue();
        speakerPlayoutUntilMs = 0L;
        totalSpeakerFramesWritten = 0L;
        refreshAudioRoute(prefAudioTarget);
        updateVoiceWakeAndFocusLocks();
        if (enable) {
            publishAudioStateAsync();
            speakerFetchThread = new Thread(() -> runSpeakerFetchLoop(generation), "SonuSpeakerFetch");
            speakerPlayoutThread = new Thread(() -> runSpeakerPlayoutLoop(generation), "SonuSpeakerPlay");
            speakerFetchThread.start();
            speakerPlayoutThread.start();
        } else {
            stopSpeakerOutputImmediately();
            publishAudioStateAsync();
        }
    }

    private void clearSpeakerJitterQueue() {
        synchronized (speakerQueueLock) {
            speakerJitterQueue.clear();
            queuedSpeakerBytes.set(0);
        }
    }

    private boolean enqueueSpeakerPcmIfCurrent(byte[] pcm, int generation) {
        if (pcm == null || pcm.length == 0) return false;
        synchronized (speakerQueueLock) {
            if (!agentMasterEnabled || !speakerStreaming
                    || generation != speakerStreamGeneration.get()) return false;
            if (!speakerJitterQueue.offer(pcm)) return false;
            queuedSpeakerBytes.addAndGet(pcm.length);
            return true;
        }
    }

    private void stopSpeakerOutputImmediately() {
        AudioTrack track = activeAudioTrack;
        if (track == null) return;
        try { track.pause(); } catch (Exception ignored) {}
        try { track.flush(); } catch (Exception ignored) {}
        try { track.stop(); } catch (Exception ignored) {}
    }

    private synchronized void stopSpeakerStreamIfCurrent(int generation) {
        if (generation != speakerStreamGeneration.get()) return;
        if (speakerStreaming) {
            speakerStreaming = false;
            bumpAudioStateSequence();
        }
        speakerStreamGeneration.incrementAndGet();
        clearSpeakerJitterQueue();
        speakerPlayoutUntilMs = 0L;
        stopSpeakerOutputImmediately();
        updateVoiceWakeAndFocusLocks();
        publishAudioStateAsync();
    }

    private int computePreRollTargetBytes() {
        // 24kHz 16-bit mono = 48,000 bytes/sec
        // Solid 240ms Wi-Fi / 400ms 4G-Cloud cushion completely eliminates mid-sentence dropouts!
        if ("low".equals(prefJitterMode)) {
            return 7680; // 160ms
        }
        if ("smooth".equals(prefJitterMode) || weakNetworkDetected) {
            return 21120; // 440ms
        }
        boolean overWan = baseUrl.startsWith("https://") || "4g_5g".equals(networkType);
        return overWan ? 19200 : 11520; // 400ms WAN / 240ms Wi-Fi LAN
    }

    public long getRemainingSpeakerPlayoutMs() {
        try {
            AudioTrack trk = activeAudioTrack;
            if (trk != null && totalSpeakerFramesWritten > 0L) {
                long head = trk.getPlaybackHeadPosition() & 0xFFFFFFFFL;
                long remFrames = Math.max(0L, totalSpeakerFramesWritten - head);
                long hwRemMs = (remFrames * 1000L) / 24000L;
                long qRemMs = (queuedSpeakerBytes.get() * 1000L) / 48000L;
                long totalRem = hwRemMs + qRemMs;
                if (totalRem > 0L) {
                    return totalRem;
                }
            }
        } catch (Exception ignored) {
        }
        long tailRem = speakerPlayoutUntilMs - System.currentTimeMillis();
        return Math.max(0L, tailRem);
    }

    public boolean isSpeakerCurrentlyTalking() {
        return speakerStreaming && (getRemainingSpeakerPlayoutMs() > 0L
                || System.currentTimeMillis() < speakerPlayoutUntilMs);
    }

    public void triggerManualBargeIn() {
        flushLocalSpeakerBuffer();
        bgHandler.post(() -> {
            try {
                WebSocket ws = activeWebSocket;
                if (wsConnected && ws != null) {
                    JSONObject msg = new JSONObject();
                    msg.put("type", "barge_in");
                    if (ws.send(msg.toString())) return;
                }
                httpPostJson("/api/mobile/barge_in", new JSONObject());
            } catch (Exception ignored) {}
        });
    }

    public void flushLocalSpeakerBuffer() {
        clearSpeakerJitterQueue();
        speakerPlayoutUntilMs = 0L;
        totalSpeakerFramesWritten = 0L;
        AudioTrack trk = activeAudioTrack;
        if (trk != null) {
            try {
                trk.pause();
                trk.flush();
                trk.play();
            } catch (Exception ignored) {}
        }
    }

    private void runSpeakerFetchLoop(int generation) {
        while (running && agentMasterEnabled && speakerStreaming
                && generation == speakerStreamGeneration.get()) {
            try {
                if (baseUrl.isEmpty() || !connected) {
                    Thread.sleep(180);
                    continue;
                }
                // When full-duplex `/ws/mobile` WebSocket is active, server pushes 0x02 speaker binary
                // frames directly with <5ms latency — zero HTTP polling needed!
                if (wsConnected && activeWebSocket != null) {
                    Thread.sleep(260);
                    continue;
                }
                String path = "/api/mobile/speaker_pcm?device_id=" + Uri.encode(deviceId)
                        + "&wait_ms=420&max_bytes=48000";
                JSONObject resp = httpGetAudioJson(path);
                if (resp == null) {
                    Thread.sleep(120);
                    continue;
                }
                if (!speakerStreaming || generation != speakerStreamGeneration.get()) break;
                int serverSeq = resp.optInt("clear_seq", -1);
                if (serverSeq >= 0) {
                    if (lastSeenClearSeq >= 0 && serverSeq != lastSeenClearSeq) {
                        flushLocalSpeakerBuffer();
                    }
                    lastSeenClearSeq = serverSeq;
                }
                String b64 = resp.optString("pcm_b64", "");
                boolean hasMore = resp.optBoolean("has_more", false);
                if (!b64.isEmpty()) {
                    byte[] pcm = Base64.decode(b64, Base64.DEFAULT);
                    if (pcm.length > 0) {
                        enqueueSpeakerPcmIfCurrent(pcm, generation);
                    }
                    // When more audio is waiting on PC, fetch immediately with ZERO sleep!
                    if (!hasMore) {
                        Thread.sleep(12);
                    }
                } else {
                    // Disabled/empty queues should not turn the HTTP fallback into a hot poll loop.
                    Thread.sleep(45);
                }
            } catch (Exception ignored) {
                try { Thread.sleep(100); } catch (Exception ignored2) {}
            }
        }
    }

    private AudioTrack buildSpeakerAudioTrack(boolean forBluetoothSco, int sr, int hwBufBytes) {
        AudioAttributes attrs = new AudioAttributes.Builder()
                .setUsage(forBluetoothSco
                        ? AudioAttributes.USAGE_VOICE_COMMUNICATION
                        : AudioAttributes.USAGE_MEDIA)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                .build();
        AudioFormat fmt = new AudioFormat.Builder()
                .setSampleRate(sr)
                .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                .build();
        AudioTrack track = new AudioTrack(attrs, fmt, hwBufBytes,
                AudioTrack.MODE_STREAM, AudioManager.AUDIO_SESSION_ID_GENERATE);
        if (preferredOutputDevice != null) {
            try { track.setPreferredDevice(preferredOutputDevice); } catch (Exception ignored) {}
        }
        track.play();
        return track;
    }

    private void runSpeakerPlayoutLoop(int generation) {
        try {
            Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_AUDIO);
        } catch (Exception ignored) {}

        final int sr = 24000;
        int minBuf = AudioTrack.getMinBufferSize(
                sr, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT);
        // 2.0 full seconds hardware playout ring buffer -> zero DMA underruns!
        final int hwBufBytes = Math.max(minBuf * 6, 96000);
        AudioTrack track = null;
        try {
            boolean trackBuiltForBt = "bluetooth_headset".equals(audioRoute) && sonuOwnsCommMode;
            totalSpeakerFramesWritten = 0L;
            track = buildSpeakerAudioTrack(trackBuiltForBt, sr, hwBufBytes);
            activeAudioTrack = track;

            boolean bufferingNewUtterance = true;
            long firstPacketWaitStartMs = 0L;
            int lastUnderrunCount = Build.VERSION.SDK_INT >= 24 ? track.getUnderrunCount() : 0;

            while (running && agentMasterEnabled && speakerStreaming
                    && generation == speakerStreamGeneration.get()) {
                if (isExternalCallActive()) {
                    clearSpeakerJitterQueue();
                    speakerPlayoutUntilMs = 0L;
                    Thread.sleep(300);
                    continue;
                }
                boolean nowBt = "bluetooth_headset".equals(audioRoute) && sonuOwnsCommMode;
                if (nowBt != trackBuiltForBt) {
                    try { track.stop(); } catch (Exception ignored) {}
                    try { track.release(); } catch (Exception ignored) {}
                    trackBuiltForBt = nowBt;
                    totalSpeakerFramesWritten = 0L;
                    track = buildSpeakerAudioTrack(trackBuiltForBt, sr, hwBufBytes);
                    activeAudioTrack = track;
                    lastUnderrunCount = Build.VERSION.SDK_INT >= 24 ? track.getUnderrunCount() : 0;
                }

                if (bufferingNewUtterance) {
                    int avail = queuedSpeakerBytes.get();
                    if (avail <= 0) {
                        firstPacketWaitStartMs = 0L;
                        Thread.sleep(16);
                        continue;
                    }
                    if (firstPacketWaitStartMs == 0L) {
                        firstPacketWaitStartMs = System.currentTimeMillis();
                    }
                    int target = computePreRollTargetBytes();
                    long waited = System.currentTimeMillis() - firstPacketWaitStartMs;
                    // Build solid 240-400ms jitter cushion, or play after 360ms for short 1-word replies!
                    if (avail < target && waited < 360L) {
                        Thread.sleep(14);
                        continue;
                    }
                    bufferingNewUtterance = false;
                } else if (Build.VERSION.SDK_INT >= 24 && queuedSpeakerBytes.get() > 0) {
                    // Mid-sentence underrun auto-recovery: if a sudden network spike caused an AudioTrack
                    // underrun, build a quick 180ms micro-cushion once so subsequent syllables never stutter!
                    int curUnderruns = track.getUnderrunCount();
                    if (curUnderruns > lastUnderrunCount) {
                        lastUnderrunCount = curUnderruns;
                        long recStart = System.currentTimeMillis();
                        while (running && speakerStreaming
                                && generation == speakerStreamGeneration.get()
                                && queuedSpeakerBytes.get() < 8640
                                && (System.currentTimeMillis() - recStart) < 185L) {
                            Thread.sleep(14);
                        }
                    }
                }

                // 680ms inter-word patience so natural breath pauses never stall mid-sentence!
                byte[] pcm = speakerJitterQueue.poll(680, TimeUnit.MILLISECONDS);
                if (!speakerStreaming || generation != speakerStreamGeneration.get()) break;
                if (pcm != null) {
                    queuedSpeakerBytes.addAndGet(-pcm.length);
                    if (queuedSpeakerBytes.get() < 0) queuedSpeakerBytes.set(0);
                    int writtenBytes = track.write(pcm, 0, pcm.length);
                    if (writtenBytes > 0) {
                        totalSpeakerFramesWritten += (writtenBytes / 2L);
                    }
                    long headFrames = track.getPlaybackHeadPosition() & 0xFFFFFFFFL;
                    long remFrames = Math.max(0L, totalSpeakerFramesWritten - headFrames);
                    long remHwMs = (remFrames * 1000L) / 24000L;
                    long nowMs = System.currentTimeMillis();
                    // Exact hardware DAC playout remaining + 820ms acoustic room reverb tail!
                    speakerPlayoutUntilMs = Math.max(speakerPlayoutUntilMs, nowMs + remHwMs + 820L);
                    WebSocket wsSpk = activeWebSocket;
                    if (wsConnected && wsSpk != null) {
                        try {
                            JSONObject spkMsg = new JSONObject();
                            spkMsg.put("type", "spk_status");
                            spkMsg.put("spk_playing_ms", remHwMs + 820L);
                            wsSpk.send(spkMsg.toString());
                        } catch (Exception ignored) {}
                    }
                    if (Build.VERSION.SDK_INT >= 24) {
                        lastUnderrunCount = track.getUnderrunCount();
                    }
                } else {
                    long headFrames = track.getPlaybackHeadPosition() & 0xFFFFFFFFL;
                    long remFrames = Math.max(0L, totalSpeakerFramesWritten - headFrames);
                    if (remFrames > 0L) {
                        long remHwMs = (remFrames * 1000L) / 24000L;
                        speakerPlayoutUntilMs = Math.max(speakerPlayoutUntilMs, System.currentTimeMillis() + remHwMs + 820L);
                    } else {
                        bufferingNewUtterance = true;
                        firstPacketWaitStartMs = 0L;
                    }
                }
            }
        } catch (Exception ignored) {
        } finally {
            if (activeAudioTrack == track) activeAudioTrack = null;
            if (track != null) {
                try { track.stop(); } catch (Exception ignored) {}
                try { track.release(); } catch (Exception ignored) {}
            }
            stopSpeakerStreamIfCurrent(generation);
        }
    }

    // ------------------------------------------------------------------
    // Live Front & Back Camera2 Streamer + Flashlight
    // ------------------------------------------------------------------
    public synchronized void switchCamera(String facing) {
        stopCameraInternal();
        if (!agentMasterEnabled || facing == null || "off".equalsIgnoreCase(facing)) {
            cameraFacing = "off";
            updateLocalizedNotification();
            return;
        }
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA)
                != PackageManager.PERMISSION_GRANTED) {
            cameraFacing = "off";
            updateLocalizedNotification();
            return;
        }
        final boolean wantFront = "front".equalsIgnoreCase(facing);
        cameraFacing = wantFront ? "front" : "back";
        updateLocalizedNotification();
        try {
            CameraManager cm = (CameraManager) getSystemService(Context.CAMERA_SERVICE);
            if (cm == null) return;
            String chosenId = null;
            for (String cid : cm.getCameraIdList()) {
                CameraCharacteristics cc = cm.getCameraCharacteristics(cid);
                Integer lens = cc.get(CameraCharacteristics.LENS_FACING);
                if (lens != null) {
                    if (wantFront && lens == CameraCharacteristics.LENS_FACING_FRONT) {
                        chosenId = cid;
                        break;
                    } else if (!wantFront && lens == CameraCharacteristics.LENS_FACING_BACK) {
                        chosenId = cid;
                        break;
                    }
                }
            }
            if (chosenId == null && cm.getCameraIdList().length > 0) {
                chosenId = cm.getCameraIdList()[0];
            }
            if (chosenId == null) return;

            final int camW = "hd".equals(prefVisQuality) ? 960 : 640;
            final int camH = "hd".equals(prefVisQuality) ? 720 : 480;
            final byte jpgQ = (byte) ("saver".equals(prefVisQuality) ? 52 : ("hd".equals(prefVisQuality) ? 80 : 68));
            final long minFrameGap = "saver".equals(prefVisQuality) ? 1150L : ("hd".equals(prefVisQuality) ? 550L : 750L);

            cameraReader = ImageReader.newInstance(camW, camH, ImageFormat.JPEG, 2);
            cameraReader.setOnImageAvailableListener(reader -> {
                Image img = reader.acquireLatestImage();
                if (img == null) return;
                try {
                    long now = System.currentTimeMillis();
                    if (now - lastCamFrameSentMs < minFrameGap) return;
                    lastCamFrameSentMs = now;
                    ByteBuffer buf = img.getPlanes()[0].getBuffer();
                    byte[] jpg = new byte[buf.remaining()];
                    buf.get(jpg);
                    sendVisionFrame("camera_" + cameraFacing, jpg, img.getWidth(), img.getHeight());
                } catch (Exception ignored) {
                } finally {
                    img.close();
                }
            }, bgHandler);

            cm.openCamera(chosenId, new CameraDevice.StateCallback() {
                @Override
                public void onOpened(CameraDevice camera) {
                    activeCamera = camera;
                    try {
                        CaptureRequest.Builder req = camera.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW);
                        req.addTarget(cameraReader.getSurface());
                        req.set(CaptureRequest.JPEG_QUALITY, jpgQ);
                        camera.createCaptureSession(
                                Collections.singletonList(cameraReader.getSurface()),
                                new CameraCaptureSession.StateCallback() {
                                    @Override
                                    public void onConfigured(CameraCaptureSession session) {
                                        cameraSession = session;
                                        try {
                                            session.setRepeatingRequest(req.build(), null, bgHandler);
                                        } catch (Exception ignored) {}
                                    }

                                    @Override
                                    public void onConfigureFailed(CameraCaptureSession session) {}
                                },
                                bgHandler);
                    } catch (Exception ignored) {}
                }

                @Override
                public void onDisconnected(CameraDevice camera) {
                    camera.close();
                    activeCamera = null;
                }

                @Override
                public void onError(CameraDevice camera, int error) {
                    camera.close();
                    activeCamera = null;
                }
            }, bgHandler);
        } catch (Exception ignored) {
            cameraFacing = "off";
        }
    }

    private synchronized void stopCameraInternal() {
        stopPhoneVideoRecording();
        try { if (cameraSession != null) cameraSession.close(); } catch (Exception ignored) {}
        cameraSession = null;
        try { if (activeCamera != null) activeCamera.close(); } catch (Exception ignored) {}
        activeCamera = null;
        try { if (cameraReader != null) cameraReader.close(); } catch (Exception ignored) {}
        cameraReader = null;
    }

    private String resolveCameraIdForFacing(CameraManager cm, boolean wantFront) throws Exception {
        String chosenId = null;
        for (String cid : cm.getCameraIdList()) {
            CameraCharacteristics cc = cm.getCameraCharacteristics(cid);
            Integer lens = cc.get(CameraCharacteristics.LENS_FACING);
            if (lens != null) {
                if (wantFront && lens == CameraCharacteristics.LENS_FACING_FRONT) {
                    chosenId = cid;
                    break;
                } else if (!wantFront && lens == CameraCharacteristics.LENS_FACING_BACK) {
                    chosenId = cid;
                    break;
                }
            }
        }
        if (chosenId == null && cm.getCameraIdList().length > 0) {
            chosenId = cm.getCameraIdList()[0];
        }
        return chosenId;
    }

    private String saveJpegToPhoneGallery(byte[] jpegBytes) {
        if (jpegBytes == null || jpegBytes.length < 128) return "";
        String fileName = "SONU_IMG_" + System.currentTimeMillis() + ".jpg";
        try {
            ContentResolver cr = getContentResolver();
            ContentValues cv = new ContentValues();
            cv.put(MediaStore.Images.Media.DISPLAY_NAME, fileName);
            cv.put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg");
            if (Build.VERSION.SDK_INT >= 29) {
                cv.put(MediaStore.Images.Media.RELATIVE_PATH, Environment.DIRECTORY_DCIM + "/SonuAI");
                cv.put(MediaStore.Images.Media.IS_PENDING, 1);
            }
            Uri uri = cr.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, cv);
            if (uri != null) {
                try (OutputStream os = cr.openOutputStream(uri)) {
                    if (os != null) {
                        os.write(jpegBytes);
                        os.flush();
                    }
                }
                if (Build.VERSION.SDK_INT >= 29) {
                    ContentValues done = new ContentValues();
                    done.put(MediaStore.Images.Media.IS_PENDING, 0);
                    cr.update(uri, done, null, null);
                }
                return "DCIM/SonuAI/" + fileName;
            }
        } catch (Exception ignored) {
        }
        return "";
    }

    /**
     * Pro Mobile Camera Photo Capture:
     * Captures a high-resolution `1280x960` photo from Front or Back Camera2, saves it directly
     * to Phone Gallery (`DCIM/SonuAI`), and returns `[galleryPath, base64Jpeg]` for PC Vision & Memory!
     */
    public String[] captureHighResPhotoSync(String facing) {
        final boolean wantFront = "front".equalsIgnoreCase(facing);
        final String restoreLiveFacing = (!"off".equals(cameraFacing)) ? cameraFacing : "";
        stopCameraInternal();

        final CountDownLatch latch = new CountDownLatch(1);
        final AtomicReference<byte[]> jpgOut = new AtomicReference<>(null);
        HandlerThread capThread = new HandlerThread("SonuPhotoSnap");
        capThread.start();
        Handler capH = new Handler(capThread.getLooper());
        ImageReader snapReader = null;
        final AtomicReference<CameraDevice> openedDev = new AtomicReference<>(null);
        final AtomicReference<CameraCaptureSession> openedSess = new AtomicReference<>(null);

        try {
            CameraManager cm = (CameraManager) getSystemService(Context.CAMERA_SERVICE);
            if (cm == null) return new String[]{"", ""};
            String camId = resolveCameraIdForFacing(cm, wantFront);
            if (camId == null) return new String[]{"", ""};

            snapReader = ImageReader.newInstance(1280, 960, ImageFormat.JPEG, 2);
            final ImageReader finalReader = snapReader;
            snapReader.setOnImageAvailableListener(r -> {
                Image img = r.acquireLatestImage();
                if (img == null) return;
                try {
                    ByteBuffer buf = img.getPlanes()[0].getBuffer();
                    byte[] bytes = new byte[buf.remaining()];
                    buf.get(bytes);
                    if (bytes.length > 256 && jpgOut.get() == null) {
                        jpgOut.set(bytes);
                        latch.countDown();
                    }
                } catch (Exception ignored) {
                } finally {
                    img.close();
                }
            }, capH);

            cm.openCamera(camId, new CameraDevice.StateCallback() {
                @Override
                public void onOpened(CameraDevice camera) {
                    openedDev.set(camera);
                    try {
                        camera.createCaptureSession(
                                Collections.singletonList(finalReader.getSurface()),
                                new CameraCaptureSession.StateCallback() {
                                    @Override
                                    public void onConfigured(CameraCaptureSession session) {
                                        openedSess.set(session);
                                        try {
                                            CaptureRequest.Builder stillReq =
                                                    camera.createCaptureRequest(CameraDevice.TEMPLATE_STILL_CAPTURE);
                                            stillReq.addTarget(finalReader.getSurface());
                                            stillReq.set(CaptureRequest.CONTROL_AF_MODE,
                                                    CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE);
                                            stillReq.set(CaptureRequest.CONTROL_AE_MODE,
                                                    CaptureRequest.CONTROL_AE_MODE_ON);
                                            stillReq.set(CaptureRequest.JPEG_QUALITY, (byte) 90);
                                            session.capture(stillReq.build(), null, capH);
                                        } catch (Exception e) {
                                            latch.countDown();
                                        }
                                    }

                                    @Override
                                    public void onConfigureFailed(CameraCaptureSession session) {
                                        latch.countDown();
                                    }
                                },
                                capH);
                    } catch (Exception e) {
                        latch.countDown();
                    }
                }

                @Override
                public void onDisconnected(CameraDevice camera) {
                    camera.close();
                    latch.countDown();
                }

                @Override
                public void onError(CameraDevice camera, int error) {
                    camera.close();
                    latch.countDown();
                }
            }, capH);

            latch.await(4200L, TimeUnit.MILLISECONDS);
        } catch (Exception ignored) {
        } finally {
            try { if (openedSess.get() != null) openedSess.get().close(); } catch (Exception ignored) {}
            try { if (openedDev.get() != null) openedDev.get().close(); } catch (Exception ignored) {}
            try { if (snapReader != null) snapReader.close(); } catch (Exception ignored) {}
            try { capThread.quitSafely(); } catch (Exception ignored) {}
        }

        if (!restoreLiveFacing.isEmpty()) {
            bgHandler.postDelayed(() -> switchCamera(restoreLiveFacing), 250L);
        }

        byte[] captured = jpgOut.get();
        if (captured == null || captured.length < 256) {
            return new String[]{"", ""};
        }
        String galleryPath = saveJpegToPhoneGallery(captured);
        String b64 = Base64.encodeToString(captured, Base64.NO_WRAP);
        return new String[]{galleryPath, b64};
    }

    /**
     * Pro Mobile MP4 Video Recorder (`Movies/SonuAI/SONU_VID_<ts>.mp4`).
     * Uses a dedicated `HandlerThread("SonuVideoRec")` and retains `activeVideoPfd` so calling
     * from any background/WebSocket thread never deadlocks or closes the FD mid-recording!
     */
    public synchronized String startPhoneVideoRecording(String facing, int maxDurationSec) {
        stopPhoneVideoRecording();
        stopCameraInternal();
        final boolean wantFront = "front".equalsIgnoreCase(facing);
        try {
            CameraManager cm = (CameraManager) getSystemService(Context.CAMERA_SERVICE);
            if (cm == null) return "";
            String camId = resolveCameraIdForFacing(cm, wantFront);
            if (camId == null) return "";

            String fileName = "SONU_VID_" + System.currentTimeMillis() + ".mp4";
            ContentResolver cr = getContentResolver();
            ContentValues cv = new ContentValues();
            cv.put(MediaStore.Video.Media.DISPLAY_NAME, fileName);
            cv.put(MediaStore.Video.Media.MIME_TYPE, "video/mp4");
            if (Build.VERSION.SDK_INT >= 29) {
                cv.put(MediaStore.Video.Media.RELATIVE_PATH, Environment.DIRECTORY_MOVIES + "/SonuAI");
            }
            Uri vidUri = cr.insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, cv);
            if (vidUri == null) return "";
            ParcelFileDescriptor pfd = cr.openFileDescriptor(vidUri, "w");
            if (pfd == null) return "";
            activeVideoPfd = pfd;

            HandlerThread recThread = new HandlerThread("SonuVideoRec");
            recThread.start();
            videoRecThread = recThread;
            final Handler recH = new Handler(recThread.getLooper());

            MediaRecorder mr = new MediaRecorder();
            boolean hasMicPerm = ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO)
                    == PackageManager.PERMISSION_GRANTED;
            // Never open the microphone as a side effect of video recording while
            // the user's independent local mic control is OFF.
            boolean includeMicAudio = hasMicPerm && micStreaming && !isExternalCallActive();
            if (includeMicAudio) {
                mr.setAudioSource(MediaRecorder.AudioSource.MIC);
            }
            mr.setVideoSource(MediaRecorder.VideoSource.SURFACE);
            mr.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4);
            mr.setOutputFile(pfd.getFileDescriptor());
            mr.setVideoEncodingBitRate(4_500_000);
            mr.setVideoFrameRate(30);
            mr.setVideoSize(1280, 720);
            mr.setVideoEncoder(MediaRecorder.VideoEncoder.H264);
            if (includeMicAudio) {
                mr.setAudioEncoder(MediaRecorder.AudioEncoder.AAC);
                mr.setAudioEncodingBitRate(128_000);
                mr.setAudioSamplingRate(44100);
            }
            mr.setMaxDuration(Math.max(5, Math.min(600, maxDurationSec)) * 1000);
            mr.prepare();

            final Surface recSurface = mr.getSurface();
            activeVideoRecorder = mr;
            activeVideoGalleryUri = vidUri;
            activeVideoDisplayPath = "Movies/SonuAI/" + fileName;

            final CountDownLatch openLatch = new CountDownLatch(1);
            cm.openCamera(camId, new CameraDevice.StateCallback() {
                @Override
                public void onOpened(CameraDevice camera) {
                    activeCamera = camera;
                    try {
                        CaptureRequest.Builder req = camera.createCaptureRequest(CameraDevice.TEMPLATE_RECORD);
                        req.addTarget(recSurface);
                        camera.createCaptureSession(
                                Collections.singletonList(recSurface),
                                new CameraCaptureSession.StateCallback() {
                                    @Override
                                    public void onConfigured(CameraCaptureSession session) {
                                        cameraSession = session;
                                        try {
                                            session.setRepeatingRequest(req.build(), null, recH);
                                            mr.start();
                                            videoRecording = true;
                                            cameraFacing = wantFront ? "front" : "back";
                                        } catch (Exception ignored) {
                                            videoRecording = false;
                                        } finally {
                                            openLatch.countDown();
                                        }
                                    }

                                    @Override
                                    public void onConfigureFailed(CameraCaptureSession session) {
                                        openLatch.countDown();
                                    }
                                },
                                recH);
                    } catch (Exception e) {
                        openLatch.countDown();
                    }
                }

                @Override
                public void onDisconnected(CameraDevice camera) {
                    camera.close();
                    activeCamera = null;
                    openLatch.countDown();
                }

                @Override
                public void onError(CameraDevice camera, int error) {
                    camera.close();
                    activeCamera = null;
                    openLatch.countDown();
                }
            }, recH);

            openLatch.await(3800L, TimeUnit.MILLISECONDS);
            if (videoRecording) {
                return activeVideoDisplayPath;
            }
        } catch (Exception ignored) {
        }
        stopPhoneVideoRecording();
        return "";
    }

    public synchronized String stopPhoneVideoRecording() {
        String savedPath = activeVideoDisplayPath;
        boolean wasRec = videoRecording;
        videoRecording = false;
        try {
            if (cameraSession != null) {
                try { cameraSession.stopRepeating(); } catch (Exception ignored) {}
                try { cameraSession.close(); } catch (Exception ignored) {}
                cameraSession = null;
            }
            if (activeCamera != null) {
                try { activeCamera.close(); } catch (Exception ignored) {}
                activeCamera = null;
            }
        } catch (Exception ignored) {}
        if (activeVideoRecorder != null) {
            try {
                if (wasRec) activeVideoRecorder.stop();
            } catch (Exception ignored) {}
            try { activeVideoRecorder.reset(); } catch (Exception ignored) {}
            try { activeVideoRecorder.release(); } catch (Exception ignored) {}
            activeVideoRecorder = null;
        }
        if (activeVideoPfd != null) {
            try { activeVideoPfd.close(); } catch (Exception ignored) {}
            activeVideoPfd = null;
        }
        if (videoRecThread != null) {
            try { videoRecThread.quitSafely(); } catch (Exception ignored) {}
            videoRecThread = null;
        }
        if (wasRec) {
            cameraFacing = "off";
        }
        activeVideoGalleryUri = null;
        activeVideoDisplayPath = "";
        return wasRec ? savedPath : "";
    }

    public boolean setFlashlight(boolean enable) {
        try {
            CameraManager cm = (CameraManager) getSystemService(Context.CAMERA_SERVICE);
            if (cm == null) return false;
            for (String cid : cm.getCameraIdList()) {
                CameraCharacteristics cc = cm.getCameraCharacteristics(cid);
                Boolean hasFlash = cc.get(CameraCharacteristics.FLASH_INFO_AVAILABLE);
                if (hasFlash != null && hasFlash) {
                    cm.setTorchMode(cid, enable);
                    return true;
                }
            }
        } catch (Exception ignored) {}
        return false;
    }

    // ------------------------------------------------------------------
    // Live MediaProjection Phone Screen Sharing
    // ------------------------------------------------------------------
    public synchronized void startMediaProjectionCapture(int resultCode, Intent data) {
        if (!agentMasterEnabled) return;
        stopScreenShare();
        try {
            pendingMediaProjectionGrant = true;
            updateLocalizedNotification();
            MediaProjectionManager mpm = (MediaProjectionManager) getSystemService(Context.MEDIA_PROJECTION_SERVICE);
            if (mpm == null) {
                pendingMediaProjectionGrant = false;
                return;
            }
            mediaProjection = mpm.getMediaProjection(resultCode, data);
            pendingMediaProjectionGrant = false;
            if (mediaProjection == null) return;

            mediaProjection.registerCallback(new MediaProjection.Callback() {
                @Override
                public void onStop() {
                    stopScreenShare();
                }
            }, bgHandler);

            DisplayMetrics dm = getResources().getDisplayMetrics();
            final int sw = "hd".equals(prefVisQuality) ? 720 : 540;
            final int sh = Math.max(960, Math.round(sw * (float) dm.heightPixels / Math.max(1f, dm.widthPixels)));
            screenReader = ImageReader.newInstance(sw, sh, PixelFormat.RGBA_8888, 2);
            screenReader.setOnImageAvailableListener(reader -> {
                Image img = reader.acquireLatestImage();
                if (img == null) return;
                try {
                    long now = System.currentTimeMillis();
                    boolean onCellular = "4g_5g".equals(networkType) || "saver".equals(prefVisQuality);
                    long minGap = onCellular ? 1350L : 820L;
                    if (now - lastScreenFrameSentMs < minGap) return;
                    lastScreenFrameSentMs = now;
                    Image.Plane plane = img.getPlanes()[0];
                    ByteBuffer buf = plane.getBuffer();
                    int pixelStride = plane.getPixelStride();
                    int rowStride = plane.getRowStride();
                    int rowPadding = rowStride - pixelStride * sw;
                    Bitmap bmp = Bitmap.createBitmap(
                            sw + rowPadding / Math.max(1, pixelStride), sh, Bitmap.Config.ARGB_8888);
                    bmp.copyPixelsFromBuffer(buf);
                    Bitmap cropped = Bitmap.createBitmap(bmp, 0, 0, sw, sh);
                    ByteArrayOutputStream bos = new ByteArrayOutputStream();
                    cropped.compress(Bitmap.CompressFormat.JPEG, onCellular ? 52 : 68, bos);
                    bmp.recycle();
                    cropped.recycle();
                    sendVisionFrame("screen", bos.toByteArray(), sw, sh);
                } catch (Exception ignored) {
                } finally {
                    img.close();
                }
            }, bgHandler);

            virtualDisplay = mediaProjection.createVirtualDisplay(
                    "SonuScreenFeed", sw, sh, dm.densityDpi,
                    DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
                    screenReader.getSurface(), null, bgHandler);
            screenSharing = true;
        } catch (Exception ignored) {
            screenSharing = false;
        }
    }

    public synchronized void stopScreenShare() {
        screenSharing = false;
        try { if (virtualDisplay != null) virtualDisplay.release(); } catch (Exception ignored) {}
        virtualDisplay = null;
        try { if (screenReader != null) screenReader.close(); } catch (Exception ignored) {}
        screenReader = null;
        try { if (mediaProjection != null) mediaProjection.stop(); } catch (Exception ignored) {}
        mediaProjection = null;
    }

    private void sendVisionFrame(String source, byte[] jpegBytes, int w, int h) {
        if (!agentMasterEnabled || jpegBytes == null || jpegBytes.length < 128) return;
        if ("screen".equals(source)) {
            latestScreenJpeg = jpegBytes;
        }
        bgHandler.post(() -> {
            try {
                JSONObject body = new JSONObject();
                body.put("type", "frame");
                body.put("device_id", deviceId);
                body.put("source", source);
                body.put("width", w);
                body.put("height", h);
                body.put("jpeg_b64", Base64.encodeToString(jpegBytes, Base64.NO_WRAP));
                WebSocket ws = activeWebSocket;
                if (wsConnected && ws != null && ws.send(body.toString())) {
                    return;
                }
                if (!baseUrl.isEmpty()) {
                    httpPostJson("/api/mobile/frame", body);
                }
            } catch (Exception ignored) {}
        });
    }

    // ------------------------------------------------------------------
    // Hybrid Edge Network Detection & Automatic Multi-Route Failover
    // ------------------------------------------------------------------
    private void refreshNetworkType() {
        try {
            ConnectivityManager cm = (ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE);
            if (cm == null) return;
            Network net = cm.getActiveNetwork();
            if (net == null) {
                networkType = "offline";
                return;
            }
            NetworkCapabilities caps = cm.getNetworkCapabilities(net);
            if (caps == null) return;
            if (caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
                    || caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)) {
                networkType = "wifi";
            } else if (caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR)
                    || caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) {
                networkType = "4g_5g";
            } else {
                networkType = "4g_5g";
            }
        } catch (Exception ignored) {}
    }

    private String discoverLanViaUdpBroadcast() {
        if (pairId == null || pairId.isEmpty()) return "";
        DatagramSocket sock = null;
        try {
            sock = new DatagramSocket();
            sock.setBroadcast(true);
            sock.setSoTimeout(520);
            byte[] probe = ("SONU_DISCOVER_V3:" + pairId).getBytes(StandardCharsets.UTF_8);

            // Send to both global 255.255.255.255 AND exact Wi-Fi /24 directed subnet broadcast!
            List<InetAddress> bcastTargets = new ArrayList<>();
            try {
                bcastTargets.add(InetAddress.getByName("255.255.255.255"));
            } catch (Exception ignored) {}
            try {
                Enumeration<NetworkInterface> nifs = NetworkInterface.getNetworkInterfaces();
                while (nifs != null && nifs.hasMoreElements()) {
                    NetworkInterface nif = nifs.nextElement();
                    if (!nif.isUp() || nif.isLoopback()) continue;
                    for (InterfaceAddress ia : nif.getInterfaceAddresses()) {
                        InetAddress bc = ia.getBroadcast();
                        if (bc instanceof Inet4Address && !bcastTargets.contains(bc)) {
                            bcastTargets.add(bc);
                        }
                    }
                }
            } catch (Exception ignored) {}

            for (InetAddress target : bcastTargets) {
                try {
                    sock.send(new DatagramPacket(probe, probe.length, target, 8766));
                } catch (Exception ignored) {}
            }

            byte[] rx = new byte[512];
            DatagramPacket replyPkt = new DatagramPacket(rx, rx.length);
            sock.receive(replyPkt);
            String msg = new String(replyPkt.getData(), 0, replyPkt.getLength(), StandardCharsets.UTF_8).trim();
            if (msg.startsWith("SONU_HERE_V3|")) {
                String[] parts = msg.split("\\|");
                if (parts.length >= 2 && parts[1].startsWith("http")) {
                    return parts[1].trim();
                }
            }
        } catch (Exception ignored) {
        } finally {
            if (sock != null) sock.close();
        }
        // Fallback if router filters UDP broadcast: parallel 32-thread /24 TCP scan (<1.6s)!
        return scanLocalWifiSubnetForSonuBridge();
    }

    private long lastSubnetScanMs = 0L;

    private String scanLocalWifiSubnetForSonuBridge() {
        long now = System.currentTimeMillis();
        if ((now - lastSubnetScanMs) < 18000L) return "";
        lastSubnetScanMs = now;

        String prefix = "";
        int myLastOctet = -1;
        try {
            Enumeration<NetworkInterface> nifs = NetworkInterface.getNetworkInterfaces();
            while (nifs != null && nifs.hasMoreElements()) {
                NetworkInterface nif = nifs.nextElement();
                if (!nif.isUp() || nif.isLoopback()) continue;
                String nm = nif.getName() != null ? nif.getName().toLowerCase(Locale.US) : "";
                if (nm.startsWith("rmnet") || nm.startsWith("ccmni") || nm.startsWith("tun")) continue;
                Enumeration<InetAddress> addrs = nif.getInetAddresses();
                while (addrs.hasMoreElements()) {
                    InetAddress a = addrs.nextElement();
                    if (a instanceof Inet4Address && !a.isLoopbackAddress()) {
                        String ip = a.getHostAddress();
                        if (ip != null && (ip.startsWith("192.168.") || ip.startsWith("10.") || ip.startsWith("172."))) {
                            int dot = ip.lastIndexOf('.');
                            if (dot > 0) {
                                prefix = ip.substring(0, dot + 1);
                                try { myLastOctet = Integer.parseInt(ip.substring(dot + 1)); } catch (Exception ignored) {}
                                break;
                            }
                        }
                    }
                }
                if (!prefix.isEmpty()) break;
            }
        } catch (Exception ignored) {}

        if (prefix.isEmpty()) return "";
        final String netPrefix = prefix;
        ExecutorService pool = Executors.newFixedThreadPool(32);
        ExecutorCompletionService<String> ecs = new ExecutorCompletionService<>(pool);
        int submitted = 0;
        for (int host = 1; host <= 254; host++) {
            if (host == myLastOctet) continue;
            final String ip = netPrefix + host;
            submitted++;
            ecs.submit(() -> {
                try (Socket s = new Socket()) {
                    s.connect(new InetSocketAddress(ip, 8765), 240);
                } catch (Exception e) {
                    return null;
                }
                String candBase = "http://" + ip + ":8765";
                Request req = new Request.Builder().url(candBase + "/api/mobile/ping").get().build();
                try (Response resp = okClient.newCall(req).execute()) {
                    if (resp.isSuccessful() && resp.body() != null) {
                        JSONObject j = new JSONObject(resp.body().string());
                        if ("sonu_mobile_bridge".equals(j.optString("service", ""))) {
                            String srvPid = j.optString("pair_id", "");
                            if (srvPid.isEmpty() || pairId == null || pairId.isEmpty() || srvPid.equals(pairId)) {
                                return candBase;
                            }
                        }
                    }
                } catch (Exception ignored) {}
                return null;
            });
        }
        try {
            long deadline = System.currentTimeMillis() + 2600L;
            for (int i = 0; i < submitted; i++) {
                long rem = deadline - System.currentTimeMillis();
                if (rem <= 20L) break;
                Future<String> fut = ecs.poll(rem, TimeUnit.MILLISECONDS);
                if (fut == null) break;
                String hit = fut.get();
                if (hit != null && !hit.isEmpty()) {
                    return hit;
                }
            }
        } catch (Exception ignored) {
        } finally {
            pool.shutdownNow();
        }
        return "";
    }

    public void syncServerCapabilitiesAsync() {
        bgHandler.post(() -> {
            try {
                JSONObject cap = httpGetJson("/api/mobile/capabilities");
                if (cap != null && cap.optBoolean("ok", false)) {
                    desktopVersion = cap.optString("desktop_version", desktopVersion);
                    remoteApkVersionCode = cap.optInt("apk_version_code", remoteApkVersionCode);
                    JSONObject h = cap.optJSONObject("pc_health");
                    if (h != null) {
                        pcCpuPct = h.optDouble("cpu_pct", 0.0);
                        pcRamPct = h.optDouble("ram_pct", 0.0);
                    }
                    if (cap.optJSONArray("quick_actions") != null) {
                        serverQuickActionsJson = cap.optJSONArray("quick_actions").toString();
                    }
                }
            } catch (Exception ignored) {
            }
        });
    }

    private String joinExtraLanUrls() {
        StringBuilder sb = new StringBuilder();
        for (String u : extraLanUrls) {
            if (u == null || u.trim().isEmpty()) continue;
            if (sb.length() > 0) sb.append(",");
            sb.append(u.trim());
        }
        return sb.toString();
    }

    private void absorbLanUrlCandidates(JSONObject obj) {
        List<String> cands = HybridEdgeCrypto.extractAllLanUrls(obj);
        for (String c : cands) {
            if (!c.isEmpty() && !extraLanUrls.contains(c)) {
                extraLanUrls.add(c);
            }
        }
        if (obj != null && obj.has("active_tasks_badge")) {
            activeTasksBadge = obj.optString("active_tasks_badge", "");
        }
    }

    public void closeActiveWebSocket() {
        wsConnected = false;
        WebSocket ws = activeWebSocket;
        activeWebSocket = null;
        if (ws != null) {
            try { ws.close(1000, "switch"); } catch (Exception ignored) {}
        }
    }

    private void ensureWebSocketConnected() {
        if (!running || !agentMasterEnabled || !connected || baseUrl == null || baseUrl.isEmpty()) return;
        if (wsConnected && activeWebSocket != null) return;
        long now = System.currentTimeMillis();
        if ((now - lastWsConnectAttemptMs) < 1400L) return;
        lastWsConnectAttemptMs = now;

        String wsBase;
        if (baseUrl.startsWith("https://")) {
            wsBase = "wss://" + baseUrl.substring(8);
        } else if (baseUrl.startsWith("http://")) {
            wsBase = "ws://" + baseUrl.substring(7);
        } else {
            return;
        }
        String wsUrl = wsBase + "/ws/mobile?device_id=" + Uri.encode(deviceId)
                + "&t=" + Uri.encode(pairToken != null ? pairToken : "");
        Request req = new Request.Builder().url(wsUrl).build();
        activeWebSocket = wsOkClient.newWebSocket(req, new WebSocketListener() {
            @Override
            public void onOpen(WebSocket webSocket, Response response) {
                try {
                    JSONObject hello = buildTelemetryJson();
                    hello.put("type", "hello");
                    webSocket.send(hello.toString());
                } catch (Exception ignored) {}
                // Publish local opt-in state before microphone uploads can use this socket.
                wsConnected = true;
                syncInstalledAppsToDesktopAsync(false);
            }

            @Override
            public void onMessage(WebSocket webSocket, ByteString bytes) {
                if (bytes == null || bytes.size() <= 1) return;
                byte kind = bytes.getByte(0);
                if (kind == 0x02 && agentMasterEnabled && speakerStreaming) {
                    byte[] pcm = bytes.substring(1).toByteArray();
                    enqueueSpeakerPcmIfCurrent(pcm, speakerStreamGeneration.get());
                }
            }

            @Override
            public void onMessage(WebSocket webSocket, String text) {
                try {
                    JSONObject msg = new JSONObject(text);
                    String tp = msg.optString("type", "");
                    if ("clear_speaker".equals(tp)) {
                        int seq = msg.optInt("clear_seq", -1);
                        if (seq >= 0) lastSeenClearSeq = seq;
                        flushLocalSpeakerBuffer();
                    } else if ("command".equals(tp)) {
                        JSONObject cmd = msg.optJSONObject("command");
                        if (cmd != null) bgHandler.post(() -> executeRemoteCommand(cmd));
                    } else if ("pc_screen_frame".equals(tp)) {
                        String b64 = msg.optString("jpeg_b64", "");
                        if (!b64.isEmpty()) {
                            byte[] rawJpg = Base64.decode(b64, Base64.DEFAULT);
                            if (rawJpg != null && rawJpg.length > 120) {
                                latestWsPcScreenBytes = rawJpg;
                                latestWsPcScreenTs = System.currentTimeMillis();
                                pcScreenEndpointMissing = false;
                                pcScreenError = "";
                            }
                        }
                    } else if ("endpoint_update".equals(tp)) {
                        String freshPub = HybridEdgeCrypto.extractWanUrl(msg);
                        String freshLan = HybridEdgeCrypto.extractLanUrl(msg);
                        if (!freshPub.isEmpty()) publicUrl = freshPub;
                        if (!freshLan.isEmpty()) lanUrl = freshLan;
                        absorbLanUrlCandidates(msg);
                        getSharedPreferences("sonu_prefs", MODE_PRIVATE).edit()
                                .putString("lan_url", lanUrl)
                                .putString("public_url", publicUrl)
                                .putString("extra_lan_urls", joinExtraLanUrls())
                                .apply();
                    } else if ("error".equals(tp) && "device_locked".equals(msg.optString("error", ""))) {
                        deviceLockedRejected = true;
                        deviceLockedOwner = msg.optString("bound_device_name", "another phone");
                        connected = false;
                        wsConnected = false;
                    } else if ("active_tasks".equals(tp) || "telemetry_ack".equals(tp)) {
                        deviceLockedRejected = false;
                        if (msg.has("badge")) {
                            activeTasksBadge = msg.optString("badge", "");
                        } else if (msg.has("active_tasks_badge")) {
                            activeTasksBadge = msg.optString("active_tasks_badge", "");
                        }
                        if ("telemetry_ack".equals(tp)) {
                            laptopName = msg.optString("laptop_name", laptopName);
                            desktopVersion = msg.optString("version", desktopVersion);
                            String freshPub = HybridEdgeCrypto.extractWanUrl(msg);
                            String freshLan = HybridEdgeCrypto.extractLanUrl(msg);
                            if (!freshPub.isEmpty()) publicUrl = freshPub;
                            if (!freshLan.isEmpty()) lanUrl = freshLan;
                            absorbLanUrlCandidates(msg);
                            getSharedPreferences("sonu_prefs", MODE_PRIVATE).edit()
                                    .putString("lan_url", lanUrl)
                                    .putString("public_url", publicUrl)
                                    .putString("extra_lan_urls", joinExtraLanUrls())
                                    .apply();
                        }
                    }
                } catch (Exception ignored) {}
            }

            @Override
            public void onClosing(WebSocket webSocket, int code, String reason) {
                wsConnected = false;
                if (activeWebSocket == webSocket) activeWebSocket = null;
            }

            @Override
            public void onFailure(WebSocket webSocket, Throwable t, Response response) {
                wsConnected = false;
                if (activeWebSocket == webSocket) activeWebSocket = null;
            }
        });
    }

    public void stopActivePcTasksAsync() {
        bgHandler.post(() -> {
            try {
                WebSocket ws = activeWebSocket;
                if (wsConnected && ws != null) {
                    JSONObject msg = new JSONObject();
                    msg.put("type", "stop_tasks");
                    msg.put("domain", "all");
                    if (ws.send(msg.toString())) {
                        activeTasksBadge = "";
                        return;
                    }
                }
                JSONObject body = new JSONObject();
                body.put("domain", "all");
                httpPostJson("/api/mobile/stop_tasks", body);
                activeTasksBadge = "";
            } catch (Exception ignored) {}
        });
    }

    private boolean applySuccessfulHandshake(String cleanUrl, JSONObject resp) {
        if (resp == null || !resp.optBoolean("ok", false)) return false;
        boolean urlChanged = !cleanUrl.equals(baseUrl);
        baseUrl = cleanUrl;
        laptopName = resp.optString("laptop_name", "Sonu AI PC");
        desktopVersion = resp.optString("version", desktopVersion);
        String freshPub = HybridEdgeCrypto.extractWanUrl(resp);
        String freshLan = HybridEdgeCrypto.extractLanUrl(resp);
        if (!freshPub.isEmpty()) publicUrl = freshPub;
        if (!freshLan.isEmpty()) lanUrl = freshLan;
        absorbLanUrlCandidates(resp);
        activeRouteLabel = cleanUrl.startsWith("https://") ? "4G/Cloud" : "Wi-Fi LAN";
        getSharedPreferences("sonu_prefs", MODE_PRIVATE).edit()
                .putString("base_url", baseUrl)
                .putString("lan_url", lanUrl)
                .putString("public_url", publicUrl)
                .putString("extra_lan_urls", joinExtraLanUrls())
                .apply();
        if (urlChanged) {
            closeActiveWebSocket();
        }
        ensureWebSocketConnected();
        syncServerCapabilitiesAsync();
        return true;
    }

    private boolean tryRouteHandshake(String candidateUrl, int timeoutMs) {
        if (candidateUrl == null || candidateUrl.isEmpty()) return false;
        String clean = candidateUrl.endsWith("/") ? candidateUrl.substring(0, candidateUrl.length() - 1) : candidateUrl;
        JSONObject resp = httpPostJsonToBase(clean, "/api/mobile/telemetry", buildTelemetryJson(), timeoutMs);
        return applySuccessfulHandshake(clean, resp);
    }

    private boolean raceCandidateRoutes(List<String> candidates, int timeoutMs) {
        if (candidates == null || candidates.isEmpty()) return false;
        if (candidates.size() == 1) {
            return tryRouteHandshake(candidates.get(0), timeoutMs);
        }
        ExecutorService pool = Executors.newFixedThreadPool(Math.min(4, candidates.size()));
        ExecutorCompletionService<Object[]> ecs = new ExecutorCompletionService<>(pool);
        final JSONObject telPayload = buildTelemetryJson();
        int submitted = 0;
        for (final String cand : candidates) {
            if (cand == null || cand.trim().isEmpty()) continue;
            final String clean = cand.trim().endsWith("/")
                    ? cand.trim().substring(0, cand.trim().length() - 1)
                    : cand.trim();
            submitted++;
            ecs.submit(() -> {
                JSONObject r = httpPostJsonToBase(clean, "/api/mobile/telemetry", telPayload, timeoutMs);
                return (r != null && r.optBoolean("ok", false)) ? new Object[]{clean, r} : null;
            });
        }
        try {
            long deadline = System.currentTimeMillis() + timeoutMs + 900L;
            for (int i = 0; i < submitted; i++) {
                long rem = Math.max(80L, deadline - System.currentTimeMillis());
                Future<Object[]> fut = ecs.poll(rem, TimeUnit.MILLISECONDS);
                if (fut == null) break;
                Object[] win = fut.get();
                if (win != null && win.length == 2) {
                    return applySuccessfulHandshake((String) win[0], (JSONObject) win[1]);
                }
            }
        } catch (Exception ignored) {
        } finally {
            pool.shutdownNow();
        }
        return false;
    }

    private boolean discoverAndFailoverRoute() {
        refreshNetworkType();
        List<String> raceList = new ArrayList<>();
        if ("wifi".equals(networkType)) {
            if (!lanUrl.isEmpty()) raceList.add(lanUrl);
            for (String ex : extraLanUrls) {
                if (!ex.isEmpty() && !raceList.contains(ex)) raceList.add(ex);
            }
            String udpFound = discoverLanViaUdpBroadcast();
            if (!udpFound.isEmpty()) {
                lanUrl = udpFound;
                if (!raceList.contains(udpFound)) raceList.add(0, udpFound);
            }
            // Fast 1.4s race across all local Wi-Fi adapters first!
            if (!raceList.isEmpty() && raceCandidateRoutes(raceList, 1450)) {
                return true;
            }
        } else {
            // Mobile Data (4G/5G) + Hotspot/USB-Tether Dual-Mode Race:
            // Race Cloud WAN URL in parallel with local LAN/Hotspot IP so BOTH remote Anywhere
            // Internet AND Phone-Hotspot-to-Laptop setups connect with zero delay!
            List<String> cellRace = new ArrayList<>();
            if (!publicUrl.isEmpty()) cellRace.add(publicUrl);
            if (!lanUrl.isEmpty() && !cellRace.contains(lanUrl)) cellRace.add(lanUrl);
            for (String ex : extraLanUrls) {
                if (!ex.isEmpty() && !cellRace.contains(ex)) cellRace.add(ex);
            }
            if (!cellRace.isEmpty() && raceCandidateRoutes(cellRace, 7200)) {
                return true;
            }
        }
        if (!publicUrl.isEmpty() && tryRouteHandshake(publicUrl, 7500)) {
            return true;
        }
        if (!pairId.isEmpty() && secretKeyHex.length() >= 32) {
            JSONObject rdv = HybridEdgeCrypto.fetchLatestEndpointsFromDeadDrop(pairId, secretKeyHex);
            if (rdv != null) {
                String newLan = HybridEdgeCrypto.extractLanUrl(rdv);
                String newPub = HybridEdgeCrypto.extractWanUrl(rdv);
                absorbLanUrlCandidates(rdv);
                if (!newLan.isEmpty()) lanUrl = newLan;
                if (!newPub.isEmpty()) publicUrl = newPub;
                getSharedPreferences("sonu_prefs", MODE_PRIVATE).edit()
                        .putString("lan_url", lanUrl)
                        .putString("public_url", publicUrl)
                        .putString("extra_lan_urls", joinExtraLanUrls())
                        .apply();
                List<String> freshRace = new ArrayList<>();
                if (!publicUrl.isEmpty()) freshRace.add(publicUrl);
                if (!lanUrl.isEmpty() && !freshRace.contains(lanUrl)) freshRace.add(lanUrl);
                for (String ex : extraLanUrls) {
                    if (!ex.isEmpty() && !freshRace.contains(ex)) freshRace.add(ex);
                }
                if (raceCandidateRoutes(freshRace, 7800)) {
                    return true;
                }
            }
        }
        return false;
    }

    // ------------------------------------------------------------------
    // Persistent Auto-Reconnect Telemetry & Command Loop (Voice-Aware Pacing!)
    // ------------------------------------------------------------------
    private void startControlLoop() {
        controlThread = new Thread(() -> {
            long lastTelemetryMs = 0L;
            long lastDeadDropAttemptMs = 0L;
            long lastWifiUpgradeCheckMs = 0L;
            while (running && agentMasterEnabled) {
                try {
                    if (baseUrl.isEmpty() && pairId.isEmpty()) {
                        connected = false;
                        Thread.sleep(900);
                        continue;
                    }
                    refreshNetworkType();
                    long now = System.currentTimeMillis();

                    boolean privateUnreachableOnCellular = !connected
                            && !"wifi".equals(networkType)
                            && HybridEdgeCrypto.isPrivateLanUrl(baseUrl);
                    if (forceImmediateFailover || privateUnreachableOnCellular) {
                        forceImmediateFailover = false;
                        if (discoverAndFailoverRoute()) {
                            connected = true;
                            lastTelemetryMs = System.currentTimeMillis();
                        } else {
                            connected = false;
                        }
                    }

                    if ("wifi".equals(networkType) && baseUrl.startsWith("https://")
                            && !lanUrl.isEmpty() && (now - lastWifiUpgradeCheckMs) > 15000L
                            && now >= (speakerPlayoutUntilMs + 1200L)) {
                        lastWifiUpgradeCheckMs = now;
                        tryRouteHandshake(lanUrl, 900);
                    }

                    if (connected) {
                        ensureWebSocketConnected();
                    }

                    // When full-duplex WebSocket is active, send lightweight JSON telemetry over WS
                    // every 8s and skip HTTP `/api/mobile/next_cmd` polling completely!
                    if (connected && wsConnected && activeWebSocket != null) {
                        if ((now - lastTelemetryMs) > 8000L) {
                            JSONObject wsTel = buildTelemetryJson();
                            wsTel.put("type", "telemetry");
                            if (activeWebSocket.send(wsTel.toString())) {
                                lastTelemetryMs = now;
                            } else {
                                wsConnected = false;
                            }
                        }
                        Thread.sleep(650L);
                        continue;
                    }

                    // Prioritize 100% of tunnel bandwidth for voice while Mic/Speaker is streaming!
                    boolean voiceBusy = micStreaming || speakerStreaming;
                    long hbInterval = voiceBusy ? 7500L : ("4g_5g".equals(networkType) ? 4500L : 3200L);

                    if (!connected || (now - lastTelemetryMs) > hbInterval) {
                        JSONObject tel = buildTelemetryJson();
                        boolean canDialCurrent = !baseUrl.isEmpty()
                                && !(!connected && "4g_5g".equals(networkType) && HybridEdgeCrypto.isPrivateLanUrl(baseUrl));
                        JSONObject pairResp = canDialCurrent ? httpPostJson("/api/mobile/telemetry", tel) : null;
                        if (pairResp != null && pairResp.optBoolean("ok", false)) {
                            connected = true;
                            laptopName = pairResp.optString("laptop_name", "Sonu AI PC");
                            absorbLanUrlCandidates(pairResp);
                            String freshPub = HybridEdgeCrypto.extractWanUrl(pairResp);
                            String freshLan = HybridEdgeCrypto.extractLanUrl(pairResp);
                            boolean changed = false;
                            if (!freshPub.isEmpty() && !freshPub.equals(publicUrl)) {
                                publicUrl = freshPub;
                                changed = true;
                            }
                            if (!freshLan.isEmpty() && !freshLan.equals(lanUrl)) {
                                lanUrl = freshLan;
                                changed = true;
                            }
                            if (changed) {
                                getSharedPreferences("sonu_prefs", MODE_PRIVATE).edit()
                                        .putString("lan_url", lanUrl)
                                        .putString("public_url", publicUrl)
                                        .putString("extra_lan_urls", joinExtraLanUrls())
                                        .apply();
                            }
                            activeRouteLabel = baseUrl.startsWith("https://") ? "4G/Cloud" : "Wi-Fi LAN";
                            lastTelemetryMs = now;
                            ensureWebSocketConnected();
                        } else {
                            connected = false;
                            if (now - lastDeadDropAttemptMs > 3000L) {
                                lastDeadDropAttemptMs = now;
                                if (discoverAndFailoverRoute()) {
                                    connected = true;
                                    lastTelemetryMs = System.currentTimeMillis();
                                }
                            }
                            if (!connected) {
                                Thread.sleep(1500);
                                continue;
                            }
                        }
                    }

                    JSONObject cmdResp = httpGetJson("/api/mobile/next_cmd?device_id=" + Uri.encode(deviceId));
                    if (cmdResp != null && cmdResp.optBoolean("ok", false) && !cmdResp.isNull("command")) {
                        JSONObject cmd = cmdResp.optJSONObject("command");
                        if (cmd != null) {
                            executeRemoteCommand(cmd);
                        }
                    } else {
                        long cmdPollGap = (voiceBusy && "4g_5g".equals(networkType)) ? 850L : ("4g_5g".equals(networkType) ? 380L : 220L);
                        Thread.sleep(cmdPollGap);
                    }
                } catch (Exception e) {
                    connected = false;
                    try { Thread.sleep(1600); } catch (Exception ignored) {}
                }
            }
        }, "SonuControlLoop");
        controlThread.start();
    }

    private JSONObject buildTelemetryJson() {
        JSONObject j = new JSONObject();
        try {
            Intent bat = registerReceiver(null, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
            int pct = 100;
            boolean chg = false;
            if (bat != null) {
                int lvl = bat.getIntExtra(BatteryManager.EXTRA_LEVEL, 100);
                int sc = bat.getIntExtra(BatteryManager.EXTRA_SCALE, 100);
                pct = Math.round(100f * lvl / Math.max(1f, sc));
                int st = bat.getIntExtra(BatteryManager.EXTRA_STATUS, -1);
                chg = (st == BatteryManager.BATTERY_STATUS_CHARGING || st == BatteryManager.BATTERY_STATUS_FULL);
            }
            j.put("device_id", deviceId);
            j.put("device_name", Build.MANUFACTURER + " " + Build.MODEL);
            j.put("model", Build.MODEL);
            j.put("android_version", Build.VERSION.RELEASE);
            j.put("mode", "native_apk");
            j.put("battery_pct", pct);
            j.put("charging", chg);
            j.put("audio_route", audioRoute);
            j.put("headset_name", headsetName);
            j.put("mic_streaming", micStreaming);
            j.put("speaker_streaming", speakerStreaming);
            j.put("audio_state_seq", audioStateSeq);
            j.put("camera_facing", cameraFacing);
            j.put("screen_sharing", screenSharing);
            j.put("video_recording", videoRecording);
            j.put("call_yield_active", callYieldActive);
            j.put("spk_playing_ms", getRemainingSpeakerPlayoutMs());
            j.put("network_type", networkType);
            j.put("app_language", AppStrings.getLang(this));
            SonuAccessibilityService accRef = SonuAccessibilityService.INSTANCE;
            j.put("accessibility_enabled", accRef != null);
            j.put("overlay_enabled", true);
            j.put("foreground_app", MobileAppSafety.currentForegroundPackage(this));
            j.put("payment_guard_available", MobileAppSafety.hasUsageAccess(this));
        } catch (Exception ignored) {}
        return j;
    }

    private List<ResolveInfo> queryAllLauncherActivities(PackageManager pm) {
        List<ResolveInfo> combined = new ArrayList<>();
        Intent mainQ = new Intent(Intent.ACTION_MAIN, null);
        mainQ.addCategory(Intent.CATEGORY_LAUNCHER);
        try {
            List<ResolveInfo> defList = pm.queryIntentActivities(mainQ, 0);
            if (defList != null) combined.addAll(defList);
        } catch (Exception ignored) {}
        try {
            List<ResolveInfo> allList = pm.queryIntentActivities(mainQ, PackageManager.MATCH_ALL);
            if (allList != null) combined.addAll(allList);
        } catch (Exception ignored) {}
        return combined;
    }

    public void syncInstalledAppsToDesktopAsync(final boolean forceNow) {
        long now = System.currentTimeMillis();
        if (!forceNow && (now - lastInstalledAppsSyncMs) < 15 * 60 * 1000L) {
            return;
        }
        lastInstalledAppsSyncMs = now;
        bgHandler.post(() -> {
            try {
                PackageManager pm = getPackageManager();
                List<ResolveInfo> resolved = queryAllLauncherActivities(pm);
                JSONArray arr = new JSONArray();
                List<String> seen = new ArrayList<>();
                for (ResolveInfo ri : resolved) {
                    if (ri == null || ri.activityInfo == null) continue;
                    String pkg = ri.activityInfo.packageName;
                    if (pkg == null || pkg.isEmpty() || seen.contains(pkg)) continue;
                    CharSequence lbl = ri.loadLabel(pm);
                    String name = (lbl != null && lbl.length() > 0) ? lbl.toString().trim() : pkg;
                    ApplicationInfo appInfo = ri.activityInfo.applicationInfo;
                    int category = appInfo != null ? appInfo.category : ApplicationInfo.CATEGORY_UNDEFINED;
                    if (MobileAppSafety.isPaymentApp(pkg, name, category)) continue;
                    seen.add(pkg);
                    JSONObject item = new JSONObject();
                    item.put("name", name);
                    item.put("package", pkg);
                    arr.put(item);
                }
                JSONObject msg = new JSONObject();
                msg.put("type", "sync_installed_apps");
                msg.put("device_name", Build.MANUFACTURER + " " + Build.MODEL);
                msg.put("apps", arr);
                WebSocket ws = activeWebSocket;
                if (wsConnected && ws != null && ws.send(msg.toString())) {
                    return;
                }
                httpPostJson("/api/mobile/sync_apps", msg);
            } catch (Exception ignored) {}
        });
    }

    private boolean isPaymentAppPackage(String packageName) {
        String pkg = packageName == null ? "" : packageName.trim();
        if (pkg.isEmpty()) return false;
        if (MobileAppSafety.isPaymentApp(pkg, pkg, ApplicationInfo.CATEGORY_UNDEFINED)) return true;
        try {
            ApplicationInfo info = getPackageManager().getApplicationInfo(pkg, 0);
            CharSequence appLabel = getPackageManager().getApplicationLabel(info);
            String label = appLabel == null ? "" : appLabel.toString();
            return MobileAppSafety.isPaymentApp(pkg, label, info.category);
        } catch (Exception ignored) {
            return false;
        }
    }

    private boolean isPaymentResolveInfo(ResolveInfo candidate) {
        if (candidate == null || candidate.activityInfo == null) return false;
        String pkg = candidate.activityInfo.packageName == null ? "" : candidate.activityInfo.packageName;
        CharSequence appLabel = candidate.loadLabel(getPackageManager());
        String label = appLabel == null ? "" : appLabel.toString();
        ApplicationInfo info = candidate.activityInfo.applicationInfo;
        int category = info == null ? ApplicationInfo.CATEGORY_UNDEFINED : info.category;
        return MobileAppSafety.isPaymentApp(pkg, label, category);
    }

    private boolean hasPaymentAppTarget(JSONObject params) {
        String[] identityKeys = {"app_name", "package", "target_app", "target_package", "application"};
        for (String key : identityKeys) {
            String value = params.optString(key, "").trim();
            if (value.isEmpty()) continue;
            if (MobileAppSafety.isPaymentApp(value, value, ApplicationInfo.CATEGORY_UNDEFINED)) return true;
            if (("package".equals(key) || "target_package".equals(key)) && isPaymentAppPackage(value)) return true;
        }
        JSONArray candidates = params.optJSONArray("candidates");
        if (candidates != null) {
            for (int i = 0; i < candidates.length(); i++) {
                String value = candidates.optString(i, "").trim();
                if (!value.isEmpty() && isPaymentAppPackage(value)) return true;
            }
        }
        return false;
    }

    private boolean maySkipPaymentForegroundCheck(String action, JSONObject params) {
        if ("sync_apps".equals(action)
                || "stop_video_record".equals(action)
                || "stop_screen_share".equals(action)
                || "mic_off".equals(action)
                || "speaker_off".equals(action)
                || "volume_up".equals(action)
                || "volume_down".equals(action)
                || "set_volume".equals(action)
                || "volume_mute".equals(action)
                || "route_audio".equals(action)
                || "media_control".equals(action)
                || "toggle_flashlight".equals(action)
                || "open_wireless_debugging".equals(action)
                || "open_accessibility_settings".equals(action)) {
            return true;
        }
        return "switch_camera".equals(action) && "off".equalsIgnoreCase(params.optString("facing", ""));
    }

    private String paymentSafetyBlockReason(String action, JSONObject params) {
        if (hasPaymentAppTarget(params)) return MobileAppSafety.BLOCK_MESSAGE;
        if (maySkipPaymentForegroundCheck(action, params)) return "";
        if (!MobileAppSafety.hasUsageAccess(this)) return MobileAppSafety.USAGE_ACCESS_REQUIRED;

        String foreground = MobileAppSafety.currentForegroundPackage(this);
        if (foreground == null || foreground.trim().isEmpty()) return MobileAppSafety.FOREGROUND_UNKNOWN;
        String label = "";
        int category = ApplicationInfo.CATEGORY_UNDEFINED;
        try {
            ApplicationInfo info = getPackageManager().getApplicationInfo(foreground, 0);
            CharSequence appLabel = getPackageManager().getApplicationLabel(info);
            label = appLabel == null ? "" : appLabel.toString();
            category = info.category;
        } catch (Exception ignored) {}
        return MobileAppSafety.isPaymentApp(foreground, label, category)
                ? MobileAppSafety.BLOCK_MESSAGE : "";
    }

    private void executeRemoteCommand(JSONObject cmd) {
        if (!agentMasterEnabled) return;
        String cmdId = cmd.optString("cmd_id", "");
        String action = cmd.optString("action", "");
        JSONObject params = cmd.optJSONObject("params");
        if (params == null) params = new JSONObject();

        boolean ok = true;
        String detail = "Done";
        String uiSummary = "";
        String photoB64 = "";
        String screenshotB64 = "";
        String galleryPath = "";
        SonuAccessibilityService acc = SonuAccessibilityService.INSTANCE;

        String adbGuide = "Pair Wireless Debugging once in SONU AI → ☰ Menu → Phone Control to enable screen scroll & touch inside external apps";
        String paymentGuardFailure = paymentSafetyBlockReason(action, params);
        try {
            if (!paymentGuardFailure.isEmpty()) {
                ok = false;
                detail = paymentGuardFailure;
            } else if ("tap".equals(action)) {
                ok = acc != null && acc.performTap((float) params.optDouble("x", 540), (float) params.optDouble("y", 960));
                detail = ok ? "Tapped screen" : adbGuide;
            } else if ("click_text".equals(action)) {
                String txt = params.optString("text", "");
                ok = acc != null && acc.clickByVisibleText(txt);
                detail = ok ? ("Tapped '" + txt + "'") : adbGuide;
            } else if ("long_press".equals(action)) {
                ok = acc != null && acc.performLongPress(
                        (float) params.optDouble("x", 540),
                        (float) params.optDouble("y", 960),
                        params.optLong("duration_ms", 650L));
                detail = ok ? "Long-pressed screen" : adbGuide;
            } else if ("swipe".equals(action)) {
                ok = acc != null && acc.performSwipe(
                        (float) params.optDouble("x1", 540),
                        (float) params.optDouble("y1", 1400),
                        (float) params.optDouble("x2", 540),
                        (float) params.optDouble("y2", 500),
                        params.optLong("duration_ms", 320L));
                detail = ok ? "Swiped screen" : adbGuide;
            } else if ("scroll".equals(action)) {
                String dir = params.optString("direction", "down");
                ok = acc != null && acc.performScroll(dir);
                detail = ok ? ("Scrolled " + dir) : adbGuide;
            } else if ("type_text".equals(action)) {
                String txt = params.optString("text", "");
                ok = acc != null && acc.typeUnicodeText(txt, params.optBoolean("submit", false));
                detail = ok ? ("Typed: " + txt) : adbGuide;
            } else if ("open_app".equals(action)) {
                String query = params.optString("query", "").trim();
                if (!query.isEmpty()) {
                    ok = launchSearchInApp(params.optString("app_name", ""), query);
                    detail = ok ? ("Searched '" + query + "' on phone") : ("Opened app for '" + query + "'");
                } else {
                    ok = launchAppByPackageOrName(
                            params.optString("package", ""),
                            params.optString("app_name", ""),
                            params.optJSONArray("candidates"));
                    detail = ok
                            ? ("Opened " + params.optString("app_name", "app") + " on phone")
                            : ("Could not open '" + params.optString("app_name", "app") + "' — check if installed on phone");
                }
            } else if ("search_in_app".equals(action)) {
                String query = params.optString("query", "").trim();
                ok = launchSearchInApp(params.optString("app_name", "youtube"), query);
                detail = ok ? ("Searched '" + query + "' on phone") : "Could not launch search";
            } else if ("send_message".equals(action)) {
                ok = handleCrossAppMessage(
                        params.optString("app_name", "whatsapp"),
                        params.optString("recipient", ""),
                        params.optString("phone", ""),
                        params.optString("text", ""),
                        params.optBoolean("submit", true));
                detail = ok ? ("Opened chat in " + params.optString("app_name", "WhatsApp")) : "Could not open chat app";
            } else if ("compose_email".equals(action)) {
                String to = params.optString("to", "").trim();
                String subj = params.optString("subject", "").trim();
                String bodyTxt = params.optString("body", "").trim();
                Intent mailIn = new Intent(Intent.ACTION_SENDTO, Uri.parse("mailto:" + Uri.encode(to)));
                if (!to.isEmpty()) mailIn.putExtra(Intent.EXTRA_EMAIL, new String[]{to});
                if (!subj.isEmpty()) mailIn.putExtra(Intent.EXTRA_SUBJECT, subj);
                if (!bodyTxt.isEmpty()) mailIn.putExtra(Intent.EXTRA_TEXT, bodyTxt);
                mailIn.setPackage("com.google.android.gm");
                if (!startIntentEverywhere(mailIn)) {
                    mailIn.setPackage(null);
                    ok = startIntentEverywhere(mailIn);
                } else {
                    ok = true;
                }
                detail = ok ? "Opened Gmail compose screen on phone" : "Could not open email app";
            } else if ("navigate_maps".equals(action)) {
                String qMap = params.optString("query", "").trim();
                boolean nav = params.optBoolean("turn_by_turn", false);
                Uri mapUri = Uri.parse(nav ? ("google.navigation:q=" + Uri.encode(qMap)) : ("geo:0,0?q=" + Uri.encode(qMap)));
                Intent mapIn = new Intent(Intent.ACTION_VIEW, mapUri);
                mapIn.setPackage("com.google.android.apps.maps");
                if (!startIntentEverywhere(mapIn)) {
                    mapIn.setPackage(null);
                    ok = startIntentEverywhere(mapIn);
                } else {
                    ok = true;
                }
                detail = ok ? ("Opened Google Maps for '" + qMap + "'") : "Could not open Google Maps";
            } else if ("set_alarm".equals(action)) {
                Intent alIn = new Intent(AlarmClock.ACTION_SET_ALARM);
                alIn.putExtra(AlarmClock.EXTRA_HOUR, params.optInt("hour", 7));
                alIn.putExtra(AlarmClock.EXTRA_MINUTES, params.optInt("minute", 0));
                alIn.putExtra(AlarmClock.EXTRA_MESSAGE, params.optString("message", "SONU AI Alarm"));
                alIn.putExtra(AlarmClock.EXTRA_SKIP_UI, true);
                ok = startIntentEverywhere(alIn);
                detail = ok ? "Alarm set on phone Clock" : "Could not set alarm";
            } else if ("set_timer".equals(action)) {
                Intent tmIn = new Intent(AlarmClock.ACTION_SET_TIMER);
                tmIn.putExtra(AlarmClock.EXTRA_LENGTH, Math.max(1, params.optInt("seconds", 60)));
                tmIn.putExtra(AlarmClock.EXTRA_MESSAGE, params.optString("message", "SONU AI Timer"));
                tmIn.putExtra(AlarmClock.EXTRA_SKIP_UI, true);
                ok = startIntentEverywhere(tmIn);
                detail = ok ? "Timer started on phone Clock" : "Could not set timer";
            } else if ("add_calendar_event".equals(action)) {
                Intent calIn = new Intent(Intent.ACTION_INSERT)
                        .setData(CalendarContract.Events.CONTENT_URI)
                        .putExtra(CalendarContract.Events.TITLE, params.optString("title", "Event"))
                        .putExtra(CalendarContract.Events.DESCRIPTION, params.optString("description", ""));
                ok = startIntentEverywhere(calIn);
                detail = ok ? "Opened Calendar event creator on phone" : "Could not open Calendar";
            } else if ("media_control".equals(action)) {
                String mc = params.optString("command", "play_pause").toLowerCase(Locale.ROOT);
                int keyCode = KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE;
                if ("next".equals(mc)) keyCode = KeyEvent.KEYCODE_MEDIA_NEXT;
                else if ("previous".equals(mc)) keyCode = KeyEvent.KEYCODE_MEDIA_PREVIOUS;
                else if ("pause".equals(mc)) keyCode = KeyEvent.KEYCODE_MEDIA_PAUSE;
                else if ("play".equals(mc)) keyCode = KeyEvent.KEYCODE_MEDIA_PLAY;
                if (audioManager != null) {
                    long evTs = SystemClock.uptimeMillis();
                    audioManager.dispatchMediaKeyEvent(new KeyEvent(evTs, evTs, KeyEvent.ACTION_DOWN, keyCode, 0));
                    audioManager.dispatchMediaKeyEvent(new KeyEvent(evTs, evTs, KeyEvent.ACTION_UP, keyCode, 0));
                }
                detail = "Dispatched phone media control: " + mc;
            } else if ("take_photo".equals(action)) {
                String[] snap = captureHighResPhotoSync(params.optString("facing", "back"));
                galleryPath = snap[0];
                photoB64 = snap[1];
                ok = !photoB64.isEmpty();
                detail = ok ? ("Captured photo -> " + galleryPath) : "Grant Camera permission on phone first";
            } else if ("start_video_record".equals(action)) {
                galleryPath = startPhoneVideoRecording(
                        params.optString("facing", "back"),
                        params.optInt("max_duration_sec", 60));
                ok = !galleryPath.isEmpty();
                detail = ok ? ("Recording MP4 video -> " + galleryPath) : "Could not start video recording (grant Camera permission)";
            } else if ("stop_video_record".equals(action)) {
                galleryPath = stopPhoneVideoRecording();
                ok = !galleryPath.isEmpty();
                detail = ok ? ("Saved MP4 video -> " + galleryPath) : "No active video recording";
            } else if ("sync_apps".equals(action)) {
                syncInstalledAppsToDesktopAsync(true);
                detail = "Syncing installed phone apps to PC memory";
            } else if ("open_wireless_debugging".equals(action) || "open_accessibility_settings".equals(action)) {
                Intent devIn = new Intent(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS);
                ok = startIntentEverywhere(devIn);
                detail = ok ? "Opened Developer / Wireless Debugging Settings on phone" : "Enable Developer Options in Settings -> About Phone first";
            } else if ("press_back".equals(action) || "press_home".equals(action)
                    || "open_recents".equals(action) || "open_notifications".equals(action)
                    || "open_quick_settings".equals(action) || "lock_screen".equals(action)
                    || "take_screenshot".equals(action)) {
                if ("press_home".equals(action)) {
                    Intent homeIn = new Intent(Intent.ACTION_MAIN);
                    homeIn.addCategory(Intent.CATEGORY_HOME);
                    ok = startIntentEverywhere(homeIn);
                    detail = ok ? "Returned to Home screen" : adbGuide;
                } else if ("take_screenshot".equals(action) && latestScreenJpeg != null && latestScreenJpeg.length > 256) {
                    galleryPath = saveJpegToPhoneGallery(latestScreenJpeg);
                    screenshotB64 = Base64.encodeToString(latestScreenJpeg, Base64.NO_WRAP);
                    ok = true;
                    detail = "Saved phone screen capture -> " + galleryPath;
                } else {
                    ok = acc != null && acc.runGlobalNav(action);
                    detail = ok ? ("Executed " + action) : adbGuide;
                }
            } else if ("get_ui_tree".equals(action)) {
                uiSummary = acc != null ? acc.dumpScreenSummary() : "";
                if (latestScreenJpeg != null && latestScreenJpeg.length > 256) {
                    screenshotB64 = Base64.encodeToString(latestScreenJpeg, Base64.NO_WRAP);
                    if (uiSummary.isEmpty()) {
                        uiSummary = "Live Mobile Screen Frame Captured (Screen Share Active)";
                    }
                }
                ok = !uiSummary.isEmpty() || !screenshotB64.isEmpty();
                detail = ok ? "Captured mobile screen state" : adbGuide;
            } else if ("switch_camera".equals(action)) {
                String f = params.optString("facing", "back");
                boolean requestDriven = params.optBoolean("sonu_request_driven_capture", false);
                if (requestDriven && ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA)
                        != PackageManager.PERMISSION_GRANTED) {
                    Intent uiIn = new Intent(this, MainActivity.class);
                    uiIn.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    uiIn.putExtra("request_camera", true);
                    uiIn.putExtra("request_camera_facing", f);
                    startActivity(uiIn);
                    detail = "Prompted Android camera permission for the requested one-shot inspection";
                } else {
                    switchCamera(f);
                    detail = "Phone camera set to: " + f;
                }
            } else if ("start_screen_share".equals(action)) {
                Intent uiIn = new Intent(this, MainActivity.class);
                uiIn.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                uiIn.putExtra("request_screen_share", true);
                startActivity(uiIn);
                detail = "Prompted screen share on phone";
            } else if ("stop_screen_share".equals(action)) {
                stopScreenShare();
                detail = "Stopped phone screen share";
            } else if ("toggle_flashlight".equals(action)) {
                boolean en = params.optBoolean("enable", true);
                ok = setFlashlight(en);
                detail = ok ? ("Flashlight " + (en ? "ON" : "OFF")) : "Flashlight unavailable";
            } else if ("set_volume".equals(action)) {
                int lvl = Math.max(0, Math.min(100, params.optInt("level", 60)));
                int actualPct = applyPhoneVolumePercent(lvl);
                detail = "Phone volume set to " + actualPct + "%";
            } else if ("volume_up".equals(action)) {
                int steps = Math.max(1, Math.min(10, params.optInt("steps", 2)));
                int actualPct = stepPhoneVolume(AudioManager.ADJUST_RAISE, steps);
                detail = "Phone volume increased to " + actualPct + "%";
            } else if ("volume_down".equals(action)) {
                int steps = Math.max(1, Math.min(10, params.optInt("steps", 2)));
                int actualPct = stepPhoneVolume(AudioManager.ADJUST_LOWER, steps);
                detail = "Phone volume decreased to " + actualPct + "%";
            } else if ("volume_mute".equals(action)) {
                boolean doMute = params.optBoolean("mute", true);
                if (audioManager != null) {
                    int adj = doMute ? AudioManager.ADJUST_MUTE : AudioManager.ADJUST_UNMUTE;
                    audioManager.adjustStreamVolume(AudioManager.STREAM_MUSIC, adj, AudioManager.FLAG_SHOW_UI);
                }
                detail = doMute ? "Phone audio muted" : "Phone audio unmuted";
            } else if ("route_audio".equals(action)) {
                refreshAudioRoute(params.optString("route", prefAudioTarget));
                detail = "Audio routed to " + audioRoute;
            } else if ("mic_on".equals(action)) {
                ok = false;
                detail = "For privacy, enable the phone microphone with its local microphone control.";
            } else if ("mic_off".equals(action)) {
                setMicStreaming(false);
                detail = "Phone mic OFF";
            } else if ("speaker_on".equals(action) || "enable_speaker_stream".equals(action)) {
                ok = false;
                detail = "Phone audio output must be enabled with its local speaker control.";
            } else if ("speaker_off".equals(action)) {
                setSpeakerStreaming(false);
                detail = "Phone audio output OFF";
            } else if ("dial_number".equals(action)) {
                Intent di = new Intent(Intent.ACTION_DIAL, Uri.parse("tel:" + params.optString("number", "")));
                ok = startIntentEverywhere(di);
                detail = "Opened dialer";
            } else if ("open_url".equals(action)) {
                String u = params.optString("url", "").trim();
                if (!u.matches("(?i)^https?://.*")) u = "https://" + u;
                Uri webUri = Uri.parse(u);
                String scheme = webUri.getScheme();
                if (!"http".equalsIgnoreCase(scheme) && !"https".equalsIgnoreCase(scheme)) {
                    ok = false;
                    detail = "Only HTTP and HTTPS links can be opened remotely.";
                } else {
                    Intent bi = new Intent(Intent.ACTION_VIEW, webUri);
                    ok = startIntentEverywhere(bi);
                    detail = ok ? "Opened URL on phone" : "Could not open this link safely";
                }
            } else {
                ok = false;
                detail = "Unsupported mobile action: " + action;
            }
        } catch (Exception e) {
            ok = false;
            detail = "Error: " + e.getMessage();
        }

        try {
            JSONObject res = new JSONObject();
            res.put("type", "cmd_result");
            res.put("cmd_id", cmdId);
            res.put("device_id", deviceId);
            res.put("ok", ok);
            res.put("result", detail);
            if (!uiSummary.isEmpty()) res.put("ui_summary", uiSummary);
            if (!photoB64.isEmpty()) res.put("photo_b64", photoB64);
            if (!screenshotB64.isEmpty()) res.put("screenshot_b64", screenshotB64);
            if (!galleryPath.isEmpty()) res.put("gallery_path", galleryPath);
            WebSocket ws = activeWebSocket;
            boolean sentOverWs = false;
            if (wsConnected && ws != null) {
                sentOverWs = ws.send(res.toString());
            }
            if (!sentOverWs) {
                httpPostJson("/api/mobile/cmd_result", res);
            }
        } catch (Exception ignored) {}
    }

    private int applyPhoneVolumePercent(int pct) {
        if (audioManager == null) return pct;
        try {
            int maxM = Math.max(1, audioManager.getStreamMaxVolume(AudioManager.STREAM_MUSIC));
            int targetM = Math.max(0, Math.min(maxM, Math.round(maxM * pct / 100f)));
            audioManager.setStreamVolume(AudioManager.STREAM_MUSIC, targetM, AudioManager.FLAG_SHOW_UI);
            if (micStreaming || speakerStreaming) {
                int maxC = Math.max(1, audioManager.getStreamMaxVolume(AudioManager.STREAM_VOICE_CALL));
                int targetC = Math.max(1, Math.min(maxC, Math.round(maxC * pct / 100f)));
                audioManager.setStreamVolume(AudioManager.STREAM_VOICE_CALL, targetC, 0);
            }
            return Math.round(100f * audioManager.getStreamVolume(AudioManager.STREAM_MUSIC) / maxM);
        } catch (Exception ignored) {
            return pct;
        }
    }

    private int stepPhoneVolume(int direction, int steps) {
        if (audioManager == null) return 50;
        try {
            for (int i = 0; i < steps; i++) {
                audioManager.adjustStreamVolume(AudioManager.STREAM_MUSIC, direction, AudioManager.FLAG_SHOW_UI);
                if (micStreaming || speakerStreaming) {
                    audioManager.adjustStreamVolume(AudioManager.STREAM_VOICE_CALL, direction, 0);
                }
            }
            int maxM = Math.max(1, audioManager.getStreamMaxVolume(AudioManager.STREAM_MUSIC));
            return Math.round(100f * audioManager.getStreamVolume(AudioManager.STREAM_MUSIC) / maxM);
        } catch (Exception ignored) {
            return 50;
        }
    }

    private boolean intentTargetsPaymentApp(Intent intent) {
        if (intent == null) return true;
        if (intent.getComponent() != null
                && isPaymentAppPackage(intent.getComponent().getPackageName())) return true;
        if (intent.getPackage() != null && isPaymentAppPackage(intent.getPackage())) return true;
        try {
            PackageManager pm = getPackageManager();
            ResolveInfo resolved = pm.resolveActivity(intent, PackageManager.MATCH_DEFAULT_ONLY);
            if (isPaymentResolveInfo(resolved)) return true;
            List<ResolveInfo> matches = pm.queryIntentActivities(intent, PackageManager.MATCH_DEFAULT_ONLY);
            if (matches != null) {
                for (ResolveInfo candidate : matches) {
                    if (isPaymentResolveInfo(candidate)) return true;
                }
            }
        } catch (Exception ignored) {}
        return false;
    }

    private boolean startIntentEverywhere(Intent intent) {
        if (intent == null || intentTargetsPaymentApp(intent)) return false;
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED);
        // Layer 1: Visible foreground MainActivity (100% immediate launch!)
        MainActivity fg = MainActivity.CURRENT;
        if (fg != null && MainActivity.IS_RESUMED) {
            try {
                fg.startActivity(intent);
                return true;
            } catch (Exception ignored) {
            }
        }
        // Layer 2: Optional Accessibility context if ever active
        SonuAccessibilityService acc = SonuAccessibilityService.INSTANCE;
        if (acc != null && acc.launchActivityDirect(intent)) {
            return true;
        }
        // Layer 3: Background Service direct launch + High-Priority Full-Screen Intent Notification for Android 14/15 Realme/ColorOS!
        boolean started = false;
        try {
            startActivity(intent);
            started = true;
        } catch (Exception ignored) {
        }
        try {
            NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
            if (nm != null) {
                String chId = "sonu_launch_high";
                if (Build.VERSION.SDK_INT >= 26) {
                    NotificationChannel ch = new NotificationChannel(chId, "SONU App Launcher", NotificationManager.IMPORTANCE_HIGH);
                    nm.createNotificationChannel(ch);
                }
                int piFlags = PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 23 ? PendingIntent.FLAG_IMMUTABLE : 0);
                PendingIntent pi = PendingIntent.getActivity(this, (int) (System.currentTimeMillis() & 0xFFFF), intent, piFlags);
                if (Build.VERSION.SDK_INT >= 34) {
                    try {
                        ActivityOptions opts = ActivityOptions.makeBasic();
                        opts.setPendingIntentBackgroundActivityStartMode(ActivityOptions.MODE_BACKGROUND_ACTIVITY_START_ALLOWED);
                        pi.send(this, 0, null, null, null, null, opts.toBundle());
                        started = true;
                    } catch (Exception ignored) {}
                }
                NotificationCompat.Builder nb = new NotificationCompat.Builder(this, chId)
                        .setSmallIcon(android.R.drawable.ic_media_play)
                        .setContentTitle("SONU AI · Opening App")
                        .setContentText("Tap if your phone blocked background launch")
                        .setPriority(NotificationCompat.PRIORITY_HIGH)
                        .setCategory(NotificationCompat.CATEGORY_CALL)
                        .setFullScreenIntent(pi, true)
                        .setContentIntent(pi)
                        .setAutoCancel(true)
                        .setTimeoutAfter(4500L);
                nm.notify(8821, nb.build());
                started = true;
            }
        } catch (Exception ignored) {
        }
        return started;
    }

    private boolean handleCrossAppMessage(String appName, String recipient, String phone, String text, boolean submit) {
        String low = (appName == null ? "whatsapp" : appName.trim().toLowerCase(Locale.ROOT));
        SonuAccessibilityService acc = SonuAccessibilityService.INSTANCE;
        try {
            // Direct phone-number deep link for WhatsApp / SMS
            if ((low.contains("whatsapp") || low.contains("হোয়াটসঅ্যাপ")) && !phone.isEmpty()) {
                String cleanPhone = phone.replaceAll("[^0-9]", "");
                Intent waIn = new Intent(Intent.ACTION_VIEW,
                        Uri.parse("https://api.whatsapp.com/send?phone=" + cleanPhone + "&text=" + Uri.encode(text)));
                waIn.setPackage("com.whatsapp");
                if (startIntentEverywhere(waIn)) {
                    if (submit && acc != null) {
                        SystemClock.sleep(1200);
                        acc.clickByVisibleText("send");
                    }
                    return true;
                }
            }
            if (low.contains("sms") || low.contains("messages")) {
                Intent smsIn = new Intent(Intent.ACTION_SENDTO, Uri.parse("smsto:" + Uri.encode(phone.isEmpty() ? recipient : phone)));
                smsIn.putExtra("sms_body", text);
                if (startIntentEverywhere(smsIn)) {
                    if (submit && acc != null) {
                        SystemClock.sleep(900);
                        acc.clickByVisibleText("send");
                    }
                    return true;
                }
            }

            // Launch target chat app (WhatsApp / Messenger / Telegram / Instagram / Discord / Fiverr)
            boolean opened = launchAppByPackageOrName("", appName, null);
            if (opened && acc != null) {
                SystemClock.sleep(950);
                return acc.smartSearchAndChat(recipient, text, submit);
            }
            if (!text.isEmpty() && recipient.isEmpty()) {
                List<String> cands = builtinPackageCandidates("", appName);
                Intent shareIn = new Intent(Intent.ACTION_SEND);
                shareIn.setType("text/plain");
                shareIn.putExtra(Intent.EXTRA_TEXT, text);
                if (!cands.isEmpty()) shareIn.setPackage(cands.get(0));
                if (startIntentEverywhere(shareIn)) return true;
            }
            return opened;
        } catch (Exception ignored) {
            return false;
        }
    }

    private boolean launchSearchInApp(String appName, String query) {
        if (MobileAppSafety.isPaymentApp("", appName, ApplicationInfo.CATEGORY_UNDEFINED)) return false;
        String low = (appName == null ? "" : appName.trim().toLowerCase(Locale.ROOT));
        String qEnc = Uri.encode(query == null ? "" : query.trim());
        try {
            if (low.contains("tiktok") || low.contains("tik tok") || low.contains("টিকটক") || low.contains("टिकटॉक")) {
                for (String uriStr : new String[]{
                        "snssdk1233://search?keyword=" + qEnc,
                        "snssdk1180://search?keyword=" + qEnc,
                        "https://www.tiktok.com/search?q=" + qEnc}) {
                    Intent in = new Intent(Intent.ACTION_VIEW, Uri.parse(uriStr));
                    if (startIntentEverywhere(in)) return true;
                }
            } else if (low.contains("youtube music") || low.contains("yt music") || low.contains("music") || low.contains("মিউজিক")) {
                Intent ytm = new Intent(Intent.ACTION_VIEW, Uri.parse("https://music.youtube.com/search?q=" + qEnc));
                ytm.setPackage("com.google.android.apps.youtube.music");
                if (startIntentEverywhere(ytm)) return true;
                Intent spIn = new Intent(Intent.ACTION_VIEW, Uri.parse("spotify:search:" + qEnc));
                if (startIntentEverywhere(spIn)) return true;
            } else if (low.contains("youtube") || low.contains("ইউটিউব") || low.contains("यूट्यूब") || low.isEmpty()) {
                Intent ytSearch = new Intent(Intent.ACTION_SEARCH);
                ytSearch.setPackage("com.google.android.youtube");
                ytSearch.putExtra("query", query);
                if (startIntentEverywhere(ytSearch)) return true;
                Intent ytWeb = new Intent(Intent.ACTION_VIEW, Uri.parse("https://www.youtube.com/results?search_query=" + qEnc));
                if (startIntentEverywhere(ytWeb)) return true;
            } else if (low.contains("play store") || low.contains("google play") || low.contains("প্লে স্টোর")) {
                Intent psIn = new Intent(Intent.ACTION_VIEW, Uri.parse("market://search?q=" + qEnc));
                if (startIntentEverywhere(psIn)) return true;
            } else if (low.contains("maps") || low.contains("ম্যাপস")) {
                Intent mapIn = new Intent(Intent.ACTION_VIEW, Uri.parse("geo:0,0?q=" + qEnc));
                mapIn.setPackage("com.google.android.apps.maps");
                if (startIntentEverywhere(mapIn)) return true;
            } else if (low.contains("fiverr") || low.contains("ফাইভার")) {
                if (launchAppByPackageOrName("com.fiverr.fiverr", "Fiverr", null)) {
                    SonuAccessibilityService acc = SonuAccessibilityService.INSTANCE;
                    if (acc != null && !query.isEmpty()) {
                        SystemClock.sleep(900);
                        acc.smartSearchAndChat("", query, true);
                    }
                    return true;
                }
            } else {
                Intent gWeb = new Intent(Intent.ACTION_VIEW, Uri.parse("https://www.google.com/search?q=" + qEnc));
                if (startIntentEverywhere(gWeb)) return true;
            }
        } catch (Exception ignored) {
        }
        return false;
    }

    private static List<String> builtinPackageCandidates(String rawPkg, String appName) {
        List<String> out = new ArrayList<>();
        if (rawPkg != null && !rawPkg.isEmpty()) out.add(rawPkg);
        String low = (appName == null ? "" : appName.trim().toLowerCase(Locale.ROOT));
        if (low.contains("tiktok") || low.contains("tik tok") || low.contains("টিকটক") || low.contains("टिकटॉक")
                || "com.zhiliaoapp.musically".equals(rawPkg)) {
            Collections.addAll(out, "com.zhiliaoapp.musically", "com.ss.android.ugc.trill", "com.zhiliaoapp.musically.go");
        } else if (low.contains("youtube music") || low.contains("yt music")) {
            Collections.addAll(out, "com.google.android.apps.youtube.music");
        } else if (low.contains("youtube") || low.contains("ইউটিউব") || low.contains("यूट्यूब")
                || "com.google.android.youtube".equals(rawPkg)) {
            Collections.addAll(out, "com.google.android.youtube", "app.revanced.android.youtube", "com.google.android.youtube.tv");
        } else if (low.contains("whatsapp") || low.contains("হোয়াটসঅ্যাপ") || low.contains("হোয়াটসঅ্যাপ") || low.contains("व्हाट्सएप")) {
            Collections.addAll(out, "com.whatsapp", "com.whatsapp.w4b");
        } else if (low.contains("messenger") || low.contains("মেসেঞ্জার") || low.contains("मैसेंजर")) {
            Collections.addAll(out, "com.facebook.orca", "com.facebook.mlite");
        } else if (low.contains("facebook") || low.contains("ফেসবুক") || low.contains("फेसबुक")) {
            Collections.addAll(out, "com.facebook.katana", "com.facebook.lite");
        } else if (low.contains("threads") || low.contains("থ্রেডস") || "com.instagram.barcelona".equals(rawPkg)) {
            Collections.addAll(out, "com.instagram.barcelona");
        } else if (low.contains("instagram") || low.contains("ইনস্টাগ্রাম") || low.contains("इंस्टाग्राम")) {
            Collections.addAll(out, "com.instagram.android", "com.instagram.lite");
        } else if (low.contains("telegram") || low.contains("টেলিগ্রাম") || low.contains("टेलीग्राम")) {
            Collections.addAll(out, "org.telegram.messenger", "org.thunderdog.challegram");
        } else if ("x".equals(low) || low.contains("twitter") || low.contains("টুইটার") || "com.twitter.android".equals(rawPkg)) {
            Collections.addAll(out, "com.twitter.android", "com.twitter.android.lite");
        } else if (low.contains("discord") || low.contains("ডিসকর্ড")) {
            Collections.addAll(out, "com.discord");
        } else if (low.contains("linkedin") || low.contains("লিংকডইন")) {
            Collections.addAll(out, "com.linkedin.android");
        } else if (low.contains("chrome") || low.contains("ক্রোম") || low.contains("क्रोम") || low.contains("browser")) {
            Collections.addAll(out, "com.android.chrome", "com.sec.android.app.sbrowser", "org.mozilla.firefox", "com.brave.browser");
        } else if (low.contains("gmail") || low.contains("জিমেইল") || low.contains("ইমেইল")) {
            Collections.addAll(out, "com.google.android.gm");
        } else if (low.contains("maps") || low.contains("ম্যাপস")) {
            Collections.addAll(out, "com.google.android.apps.maps");
        } else if (low.contains("capcut") || low.contains("ক্যাপকট")) {
            Collections.addAll(out, "com.lemon.lvoverseas", "com.lemon.lv");
        } else if (low.contains("gallery") || low.contains("photos") || low.contains("গ্যালারি")) {
            Collections.addAll(out, "com.coloros.gallery3d", "com.oplus.gallery", "com.google.android.apps.photos",
                    "com.sec.android.gallery3d", "com.miui.gallery");
        } else if (low.contains("files") || low.contains("file manager") || low.contains("ফাইলস")) {
            Collections.addAll(out, "com.google.android.apps.nbu.files", "com.coloros.filemanager",
                    "com.oplus.filemanager", "com.sec.android.app.myfiles", "com.mi.android.globalFileexplorer",
                    "com.android.documentsui");
        } else if (low.contains("google home") || low.contains("গুগল হোম")) {
            Collections.addAll(out, "com.google.android.apps.chromecast.app");
        } else if (low.contains("clock") || low.contains("alarm") || low.contains("ঘড়ি") || low.contains("ঘড়ি")) {
            Collections.addAll(out, "com.google.android.deskclock", "com.coloros.alarmclock",
                    "com.oplus.alarmclock", "com.sec.android.app.clockpackage", "com.android.deskclock");
        } else if (low.contains("fiverr") || low.contains("ফাইভার")) {
            Collections.addAll(out, "com.fiverr.fiverr");
        } else if (low.contains("calendar") || low.contains("ক্যালেন্ডার")) {
            Collections.addAll(out, "com.google.android.calendar", "com.coloros.calendar",
                    "com.oplus.calendar", "com.samsung.android.calendar", "com.android.calendar");
        } else if (low.contains("play store") || low.contains("google play") || low.contains("প্লে স্টোর")) {
            Collections.addAll(out, "com.android.vending");
        } else if (low.contains("drive") || low.contains("ড্রাইভ")) {
            Collections.addAll(out, "com.google.android.apps.docs");
        } else if (low.contains("contacts") || low.contains("কন্টাক্টস")) {
            Collections.addAll(out, "com.google.android.contacts", "com.coloros.phonemanager",
                    "com.samsung.android.app.contacts", "com.android.contacts");
        } else if (low.contains("music") || low.contains("মিউজিক") || low.contains("গান") || low.contains("spotify")) {
            Collections.addAll(out, "com.heytap.music", "com.oplus.music", "com.coloros.musiclink",
                    "com.spotify.music", "com.google.android.apps.youtube.music", "com.miui.player",
                    "com.sec.android.app.music");
        } else if (low.contains("imo") || low.contains("ইমো")) {
            Collections.addAll(out, "com.imo.android.imoim", "com.imo.android.imoimhd");
        }
        return out;
    }

    private boolean launchAppByPackageOrName(String pkg, String appName, JSONArray extraCandidates) {
        PackageManager pm = getPackageManager();
        String safePkg = pkg == null ? "" : pkg.trim();
        String safeName = appName == null ? "" : appName.trim();
        if (MobileAppSafety.isPaymentApp(safePkg, safeName, ApplicationInfo.CATEGORY_UNDEFINED)
                || (!safePkg.isEmpty() && isPaymentAppPackage(safePkg))) return false;
        try {
            if (safePkg.startsWith("android.settings.") || "settings".equalsIgnoreCase(safeName)
                    || safeName.contains("সেটিংস") || safeName.contains("सेटिंग्स")) {
                return startIntentEverywhere(new Intent(Settings.ACTION_SETTINGS));
            }
            if (safePkg.startsWith("android.media.action.") || "camera".equalsIgnoreCase(safeName)
                    || safeName.contains("ক্যামেরা") || safeName.contains("कैमरा")) {
                if (startIntentEverywhere(new Intent("android.media.action.STILL_IMAGE_CAMERA"))) return true;
                return startIntentEverywhere(new Intent(safePkg.isEmpty() ? "android.media.action.IMAGE_CAPTURE" : safePkg));
            }
            if (safePkg.startsWith("android.intent.action.")) {
                return startIntentEverywhere(new Intent(safePkg));
            }

            // Layer 1: Try explicit + regional candidate package IDs, excluding payment apps.
            List<String> candidates = new ArrayList<>();
            for (String candidate : builtinPackageCandidates(safePkg, safeName)) {
                if (candidate != null && !candidate.isEmpty()
                        && !isPaymentAppPackage(candidate)
                        && !candidates.contains(candidate)) {
                    candidates.add(candidate);
                }
            }
            if (extraCandidates != null) {
                for (int i = 0; i < extraCandidates.length(); i++) {
                    String c = extraCandidates.optString(i, "").trim();
                    if (!c.isEmpty()
                            && !isPaymentAppPackage(c)
                            && !candidates.contains(c)) candidates.add(c);
                }
            }
            for (String candPkg : candidates) {
                if (candPkg == null || candPkg.isEmpty() || isPaymentAppPackage(candPkg)) continue;
                Intent li = pm.getLaunchIntentForPackage(candPkg);
                if (li != null && startIntentEverywhere(li)) {
                    return true;
                }
            }

            // Layer 2: Fuzzy Launcher Activity scan across ALL installed apps (Android 11-15 `<queries>` EFP-Clean!)
            String needle = safeName.toLowerCase(Locale.ROOT).replaceAll("[^\\p{L}\\p{N}]", "");
            if (!needle.isEmpty()) {
                List<ResolveInfo> resolved = queryAllLauncherActivities(pm);
                ResolveInfo bestMatch = null;
                for (ResolveInfo ri : resolved) {
                    if (ri == null || ri.activityInfo == null) continue;
                    CharSequence lblCs = ri.loadLabel(pm);
                    String rPkg = ri.activityInfo.packageName != null ? ri.activityInfo.packageName.toLowerCase(Locale.ROOT) : "";
                    ApplicationInfo candidateInfo = ri.activityInfo.applicationInfo;
                    int candidateCategory = candidateInfo != null
                            ? candidateInfo.category : ApplicationInfo.CATEGORY_UNDEFINED;
                    String paymentLabel = lblCs == null ? "" : lblCs.toString();
                    if (MobileAppSafety.isPaymentApp(rPkg, paymentLabel, candidateCategory)) continue;
                    String lbl = paymentLabel.toLowerCase(Locale.ROOT).replaceAll("[^\\p{L}\\p{N}]", "");
                    if (lbl.equals(needle)) {
                        bestMatch = ri;
                        break;
                    }
                    if (bestMatch == null && ((!lbl.isEmpty() && (lbl.contains(needle) || needle.contains(lbl)))
                            || rPkg.contains(needle))) {
                        bestMatch = ri;
                    }
                }
                if (bestMatch != null && bestMatch.activityInfo != null) {
                    Intent compIntent = new Intent(Intent.ACTION_MAIN);
                    compIntent.addCategory(Intent.CATEGORY_LAUNCHER);
                    compIntent.setClassName(bestMatch.activityInfo.packageName, bestMatch.activityInfo.name);
                    if (startIntentEverywhere(compIntent)) {
                        return true;
                    }
                    Intent pkgIntent = pm.getLaunchIntentForPackage(bestMatch.activityInfo.packageName);
                    if (pkgIntent != null && startIntentEverywhere(pkgIntent)) {
                        return true;
                    }
                }
            }

            // Layer 3: Custom Deep-Link URI Scheme fallback (works even on strict OEM skins!)
            String lowName = safeName.toLowerCase(Locale.ROOT);
            String[] deepSchemes = null;
            if (lowName.contains("tiktok") || lowName.contains("টিকটক") || lowName.contains("टिकटॉक")) {
                deepSchemes = new String[]{"snssdk1233://feed", "snssdk1180://feed"};
            } else if (lowName.contains("youtube") || lowName.contains("ইউটিউব") || lowName.contains("यूट्यूब")) {
                deepSchemes = new String[]{"vnd.youtube://", "https://m.youtube.com"};
            } else if (lowName.contains("whatsapp") || lowName.contains("হোয়াটসঅ্যাপ")) {
                deepSchemes = new String[]{"whatsapp://app"};
            } else if (lowName.contains("facebook") || lowName.contains("ফেসবুক")) {
                deepSchemes = new String[]{"fb://feed"};
            } else if (lowName.contains("instagram") || lowName.contains("ইনস্টাগ্রাম")) {
                deepSchemes = new String[]{"instagram://app"};
            } else if (lowName.contains("telegram") || lowName.contains("টেলিগ্রাম")) {
                deepSchemes = new String[]{"tg://resolve"};
            }
            if (deepSchemes != null) {
                for (String uriStr : deepSchemes) {
                    Intent di = new Intent(Intent.ACTION_VIEW, Uri.parse(uriStr));
                    if (startIntentEverywhere(di)) {
                        return true;
                    }
                }
            }
        } catch (Exception ignored) {}
        return false;
    }

    // ------------------------------------------------------------------
    // OkHttp 4.12 Connection-Pooled Transport (Control + Dedicated Audio Pool)
    // ------------------------------------------------------------------
    private static final MediaType JSON_MEDIA = MediaType.get("application/json; charset=utf-8");

    private Request.Builder buildSignedRequest(String fullUrl, String pathWithQuery) {
        // Note: `sonuAuthInterceptor` attaches fresh per-attempt X-Sonu-Token / X-Sonu-Nonce / X-Sonu-Sig
        // on every socket connection (preventing HTTP 401 on OkHttp retryOnConnectionFailure!).
        return new Request.Builder().url(fullUrl);
    }

    public JSONObject httpPostAudioJson(String path, JSONObject body) {
        if (baseUrl == null || baseUrl.isEmpty()) return null;
        Request req = buildSignedRequest(baseUrl + path, path)
                .post(RequestBody.create(body.toString(), JSON_MEDIA))
                .build();
        try (Response resp = audioOkClient.newCall(req).execute()) {
            if (!resp.isSuccessful() || resp.body() == null) return null;
            return new JSONObject(resp.body().string());
        } catch (Exception e) {
            return null;
        }
    }

    public JSONObject httpGetAudioJson(String pathWithQuery) {
        if (baseUrl == null || baseUrl.isEmpty()) return null;
        Request req = buildSignedRequest(baseUrl + pathWithQuery, pathWithQuery).get().build();
        try (Response resp = audioOkClient.newCall(req).execute()) {
            if (!resp.isSuccessful() || resp.body() == null) return null;
            return new JSONObject(resp.body().string());
        } catch (Exception e) {
            return null;
        }
    }

    public JSONObject httpPostJson(String path, JSONObject body) {
        int tmo = "4g_5g".equals(networkType) ? 7500 : 4000;
        return httpPostJsonToBase(baseUrl, path, body, tmo);
    }

    public JSONObject httpPostJsonToBase(String targetBase, String path, JSONObject body, int connectTimeoutMs) {
        if (targetBase == null || targetBase.isEmpty()) return null;
        OkHttpClient client = connectTimeoutMs == 7000 ? okClient : okClient.newBuilder()
                .connectTimeout(connectTimeoutMs, TimeUnit.MILLISECONDS)
                .readTimeout(Math.max(5500, connectTimeoutMs + 2500), TimeUnit.MILLISECONDS)
                .build();
        Request req = buildSignedRequest(targetBase + path, path)
                .post(RequestBody.create(body.toString(), JSON_MEDIA))
                .build();
        try (Response resp = client.newCall(req).execute()) {
            if (resp.code() == 403 && resp.body() != null) {
                try {
                    JSONObject errObj = new JSONObject(resp.body().string());
                    if ("device_locked".equals(errObj.optString("error", ""))) {
                        deviceLockedRejected = true;
                        deviceLockedOwner = errObj.optString("bound_device_name", "another phone");
                    }
                } catch (Exception ignored) {}
                return null;
            }
            if (!resp.isSuccessful() || resp.body() == null) return null;
            deviceLockedRejected = false;
            return new JSONObject(resp.body().string());
        } catch (Exception e) {
            return null;
        }
    }

    public JSONObject httpGetJson(String pathWithQuery) {
        if (baseUrl == null || baseUrl.isEmpty()) return null;
        Request req = buildSignedRequest(baseUrl + pathWithQuery, pathWithQuery).get().build();
        try (Response resp = okClient.newCall(req).execute()) {
            if (!resp.isSuccessful() || resp.body() == null) return null;
            return new JSONObject(resp.body().string());
        } catch (Exception e) {
            return null;
        }
    }

    private void recordPcScreenHttpError(Response resp) {
        if (resp == null) return;
        int code = resp.code();
        String bodyText = "";
        try {
            if (resp.body() != null) bodyText = resp.body().string();
        } catch (Exception ignored) {}
        String apiError = "";
        try {
            apiError = new JSONObject(bodyText).optString("error", "").trim();
        } catch (Exception ignored) {}

        pcScreenEndpointMissing = code == 404;
        if (code == 404) {
            pcScreenError = "endpoint_missing";
        } else if ("screen_consent_required".equalsIgnoreCase(apiError)) {
            pcScreenError = "screen_consent_required";
        } else if ("screen_capture_unavailable".equalsIgnoreCase(apiError)) {
            pcScreenError = "screen_capture_unavailable";
        } else if ("device_locked".equalsIgnoreCase(apiError)) {
            pcScreenError = "device_locked";
        } else if (code == 401) {
            pcScreenError = "invalid_pairing_credentials";
        } else {
            pcScreenError = "http_" + code;
        }
    }

    public byte[] httpGetBytes(String pathWithQuery) {
        if (baseUrl == null || baseUrl.isEmpty()) return null;
        Request req = buildSignedRequest(baseUrl + pathWithQuery, pathWithQuery)
                .header("Cache-Control", "no-cache")
                .get()
                .build();
        boolean screenRequest = pathWithQuery != null && pathWithQuery.contains("pc_screen_frame");
        OkHttpClient targetClient = screenRequest ? screenOkClient : okClient;
        try (Response resp = targetClient.newCall(req).execute()) {
            if (!resp.isSuccessful() || resp.body() == null) {
                if (screenRequest) recordPcScreenHttpError(resp);
                return null;
            }
            if (screenRequest) {
                pcScreenEndpointMissing = false;
                pcScreenError = "";
            }
            return resp.body().bytes();
        } catch (Exception e) {
            if (screenRequest) {
                pcScreenEndpointMissing = false;
                pcScreenError = "network_error";
            }
            return null;
        }
    }

    public byte[] fetchPcScreenFrameBytes() {
        long now = System.currentTimeMillis();
        refreshNetworkType();
        boolean voiceBusy = micStreaming || speakerStreaming;
        boolean fastWifi = "wifi".equals(networkType) && !weakNetworkDetected && !voiceBusy;
        boolean constrained = weakNetworkDetected || voiceBusy;
        // Use full-resolution text-friendly frames on Wi-Fi; voice or weak links
        // keep a moderate profile so the live screen cannot starve microphone audio.
        int screenWidth = fastWifi ? 1600 : (constrained ? 1120 : 1280);
        int screenQuality = fastWifi ? 84 : (constrained ? 74 : 80);
        // 1. Primary: isolated low-priority binary JPEG over screenOkClient (NEVER blocks audioOkClient!)
        if (baseUrl != null && !baseUrl.isEmpty()) {
            byte[] bin = httpGetBytes("/api/mobile/pc_screen_frame?ts=" + now
                    + "&w=" + screenWidth + "&q=" + screenQuality);
            if (bin != null && bin.length > 120) {
                return bin;
            }
            // These server-side failures cannot be repaired by retrying the JSON transport.
            // A 404 is different: older desktop builds may still support the WebSocket route.
            if ("screen_consent_required".equals(pcScreenError)
                    || "screen_capture_unavailable".equals(pcScreenError)
                    || "invalid_pairing_credentials".equals(pcScreenError)
                    || "device_locked".equals(pcScreenError)) {
                return null;
            }
            // Skip heavy Base64 JSON fallback while voice is actively streaming on weak networks!
            if (!voiceBusy || !weakNetworkDetected) {
                Request req = buildSignedRequest(
                        baseUrl + "/api/mobile/pc_screen_frame?fmt=json&ts=" + now
                                + "&w=" + screenWidth + "&q=" + screenQuality,
                        "/api/mobile/pc_screen_frame?fmt=json&ts=" + now
                                + "&w=" + screenWidth + "&q=" + screenQuality)
                        .header("Cache-Control", "no-cache")
                        .get()
                        .build();
                try (Response resp = screenOkClient.newCall(req).execute()) {
                    if (resp.isSuccessful() && resp.body() != null) {
                        JSONObject js = new JSONObject(resp.body().string());
                        if (js.optBoolean("ok", false)) {
                            String b64 = js.optString("jpeg_b64", "");
                            if (!b64.isEmpty()) {
                                byte[] decoded = Base64.decode(b64, Base64.DEFAULT);
                                if (decoded != null && decoded.length > 120) {
                                    pcScreenEndpointMissing = false;
                                    pcScreenError = "";
                                    return decoded;
                                }
                            }
                        }
                    } else {
                        recordPcScreenHttpError(resp);
                    }
                } catch (Exception ignored) {
                    if (pcScreenError.isEmpty()) pcScreenError = "network_error";
                }
            }
        }
        // 3. Fallback: Request frame over WebSocket ONLY when Voice is NOT streaming
        // (protects 100% of WebSocket bandwidth for Mic/Speaker on weak networks!)
        WebSocket ws = activeWebSocket;
        if (!voiceBusy && ws != null && wsConnected && ws.queueSize() < 8192L) {
            try {
                JSONObject request = new JSONObject();
                request.put("type", "req_pc_screen");
                request.put("max_width", screenWidth);
                request.put("quality", screenQuality);
                ws.send(request.toString());
            } catch (Exception ignored) {}
            if (latestWsPcScreenBytes != null && (now - latestWsPcScreenTs) < 5000L) {
                return latestWsPcScreenBytes;
            }
        }
        return null;
    }

    public void sendPcRemoteAsync(JSONObject payload) {
        if (!agentMasterEnabled) return;
        bgHandler.post(() -> httpPostJson("/api/mobile/pc_remote", payload));
    }

    public void downloadAndInstallOtaApk(Runnable onError) {
        new Thread(() -> {
            try {
                if (baseUrl == null || baseUrl.isEmpty()) throw new RuntimeException("Not connected");
                String dlPath = "/download/SonuMobile-Companion.apk";
                Request req = buildSignedRequest(baseUrl + dlPath, dlPath).get().build();
                OkHttpClient dlClient = okClient.newBuilder()
                        .readTimeout(60, TimeUnit.SECONDS)
                        .build();
                try (Response resp = dlClient.newCall(req).execute()) {
                    if (!resp.isSuccessful() || resp.body() == null) throw new RuntimeException("HTTP " + resp.code());
                    File otaDir = new File(getCacheDir(), "ota");
                    if (!otaDir.exists()) otaDir.mkdirs();
                    File apkFile = new File(otaDir, "SonuMobile-Update.apk");
                    try (InputStream is = resp.body().byteStream();
                         FileOutputStream fos = new FileOutputStream(apkFile)) {
                        byte[] buf = new byte[16384];
                        int n;
                        while ((n = is.read(buf)) > 0) fos.write(buf, 0, n);
                    }
                    Uri apkUri = FileProvider.getUriForFile(this, getPackageName() + ".fileprovider", apkFile);
                    Intent install = new Intent(Intent.ACTION_VIEW);
                    install.setDataAndType(apkUri, "application/vnd.android.package-archive");
                    install.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_GRANT_READ_URI_PERMISSION);
                    startActivity(install);
                }
            } catch (Exception e) {
                if (onError != null) new Handler(Looper.getMainLooper()).post(onError);
            }
        }, "SonuOtaInstaller").start();
    }

    @Override
    public void onDestroy() {
        running = false;
        closeActiveWebSocket();
        stopCameraInternal();
        stopScreenShare();
        try {
            if (audioManager != null) {
                if (audioDeviceCallback != null) {
                    audioManager.unregisterAudioDeviceCallback(audioDeviceCallback);
                }
                audioManager.setSpeakerphoneOn(false);
                audioManager.setMode(AudioManager.MODE_NORMAL);
            }
        } catch (Exception ignored) {}
        try {
            ConnectivityManager cm = (ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE);
            if (cm != null && networkCallback != null) {
                cm.unregisterNetworkCallback(networkCallback);
            }
        } catch (Exception ignored) {}
        try {
            if (wifiHighPerfLock != null && wifiHighPerfLock.isHeld()) {
                wifiHighPerfLock.release();
            }
        } catch (Exception ignored) {}
        try {
            if (voiceCpuWakeLock != null && voiceCpuWakeLock.isHeld()) {
                voiceCpuWakeLock.release();
            }
            if (audioManager != null && Build.VERSION.SDK_INT >= 26 && activeAudioFocusReq != null) {
                audioManager.abandonAudioFocusRequest(activeAudioFocusReq);
                activeAudioFocusReq = null;
            }
        } catch (Exception ignored) {}
        if (bgThread != null) bgThread.quitSafely();
        if (INSTANCE == this) INSTANCE = null;
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
