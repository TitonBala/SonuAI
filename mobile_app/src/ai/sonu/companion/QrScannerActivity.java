package ai.sonu.companion;

import android.Manifest;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.util.Size;
import android.view.Gravity;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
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

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Tri-Lingual CameraX + Google MLKit Live QR Scanner Activity (v2.5.0).
 */
public class QrScannerActivity extends AppCompatActivity {
    private static final int REQ_CAM = 401;
    private PreviewView previewView;
    private ExecutorService cameraExecutor;
    private BarcodeScanner barcodeScanner;
    private Camera activeCam;
    private boolean torchOn = false;
    private final AtomicBoolean matched = new AtomicBoolean(false);

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        cameraExecutor = Executors.newSingleThreadExecutor();
        BarcodeScannerOptions opts = new BarcodeScannerOptions.Builder()
                .setBarcodeFormats(Barcode.FORMAT_QR_CODE)
                .build();
        barcodeScanner = BarcodeScanning.getClient(opts);

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.parseColor("#0D0812"));

        previewView = new PreviewView(this);
        root.addView(previewView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT));

        // Center Neon Scan Frame Overlay
        FrameLayout scanBox = new FrameLayout(this);
        GradientDrawable boxBg = new GradientDrawable();
        boxBg.setColor(Color.parseColor("#18F472B6"));
        boxBg.setCornerRadius(dp(24));
        boxBg.setStroke(dp(3), Color.parseColor("#F472B6"));
        scanBox.setBackground(boxBg);
        FrameLayout.LayoutParams boxLp = new FrameLayout.LayoutParams(dp(250), dp(250));
        boxLp.gravity = Gravity.CENTER;
        root.addView(scanBox, boxLp);

        // Top Header
        LinearLayout hud = new LinearLayout(this);
        hud.setOrientation(LinearLayout.VERTICAL);
        hud.setGravity(Gravity.CENTER_HORIZONTAL);
        hud.setPadding(dp(20), dp(42), dp(20), dp(28));
        hud.setBackgroundColor(Color.parseColor("#AA120C16"));

        String customTitle = getIntent() != null ? getIntent().getStringExtra("custom_title") : null;
        String customSub = getIntent() != null ? getIntent().getStringExtra("custom_sub") : null;

        TextView title = new TextView(this);
        title.setText((customTitle != null && !customTitle.isEmpty()) ? customTitle : AppStrings.t(this, "qr_gate_title"));
        title.setTextColor(Color.WHITE);
        title.setTextSize(17f);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setGravity(Gravity.CENTER);
        hud.addView(title);

        TextView sub = new TextView(this);
        sub.setText((customSub != null && !customSub.isEmpty()) ? customSub : AppStrings.t(this, "qr_gate_sub"));
        sub.setTextColor(Color.parseColor("#CBD5E1"));
        sub.setTextSize(12.5f);
        sub.setGravity(Gravity.CENTER);
        sub.setPadding(0, dp(6), 0, 0);
        hud.addView(sub);

        FrameLayout.LayoutParams hudTopLp = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.WRAP_CONTENT);
        hudTopLp.gravity = Gravity.TOP;
        root.addView(hud, hudTopLp);

        // Bottom Controls
        LinearLayout bottomRow = new LinearLayout(this);
        bottomRow.setOrientation(LinearLayout.HORIZONTAL);
        bottomRow.setGravity(Gravity.CENTER);
        bottomRow.setPadding(dp(20), dp(12), dp(20), dp(34));

        Button btnTorch = makeBtn(AppStrings.t(this, "qr_flash_off"), "#2A1B38");
        btnTorch.setOnClickListener(v -> {
            if (activeCam != null && activeCam.getCameraInfo().hasFlashUnit()) {
                torchOn = !torchOn;
                activeCam.getCameraControl().enableTorch(torchOn);
                btnTorch.setText(AppStrings.t(this, torchOn ? "qr_flash_on" : "qr_flash_off"));
            }
        });
        LinearLayout.LayoutParams lp1 = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        lp1.rightMargin = dp(10);
        bottomRow.addView(btnTorch, lp1);

        Button btnClose = makeBtn(AppStrings.t(this, "qr_close"), "#3F1D2E");
        btnClose.setOnClickListener(v -> finish());
        LinearLayout.LayoutParams lp2 = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        bottomRow.addView(btnClose, lp2);

        FrameLayout.LayoutParams btmLp = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.WRAP_CONTENT);
        btmLp.gravity = Gravity.BOTTOM;
        root.addView(bottomRow, btmLp);

        setContentView(root);

        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            startCamera();
        } else {
            ActivityCompat.requestPermissions(this, new String[]{Manifest.permission.CAMERA}, REQ_CAM);
        }
    }

    private Button makeBtn(String label, String hex) {
        Button b = new Button(this);
        b.setText(label);
        b.setAllCaps(false);
        b.setTextColor(Color.WHITE);
        b.setTextSize(13.5f);
        GradientDrawable gd = new GradientDrawable();
        gd.setColor(Color.parseColor(hex));
        gd.setCornerRadius(dp(14));
        gd.setStroke(dp(1), Color.parseColor("#64748B"));
        b.setBackground(gd);
        b.setPadding(dp(14), dp(12), dp(14), dp(12));
        return b;
    }

    private void startCamera() {
        ListenableFuture<ProcessCameraProvider> future = ProcessCameraProvider.getInstance(this);
        future.addListener(() -> {
            try {
                ProcessCameraProvider provider = future.get();
                Preview preview = new Preview.Builder().build();
                preview.setSurfaceProvider(previewView.getSurfaceProvider());

                ImageAnalysis analysis = new ImageAnalysis.Builder()
                        .setTargetResolution(new Size(1280, 720))
                        .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                        .build();
                analysis.setAnalyzer(cameraExecutor, this::analyzeFrame);

                provider.unbindAll();
                activeCam = provider.bindToLifecycle(this, CameraSelector.DEFAULT_BACK_CAMERA, preview, analysis);
            } catch (Exception e) {
                Toast.makeText(this, "Camera: " + e.getMessage(), Toast.LENGTH_SHORT).show();
            }
        }, ContextCompat.getMainExecutor(this));
    }

    @androidx.annotation.OptIn(markerClass = androidx.camera.core.ExperimentalGetImage.class)
    private void analyzeFrame(@NonNull ImageProxy imageProxy) {
        if (matched.get() || imageProxy.getImage() == null) {
            imageProxy.close();
            return;
        }
        InputImage img = InputImage.fromMediaImage(imageProxy.getImage(),
                imageProxy.getImageInfo().getRotationDegrees());
        barcodeScanner.process(img)
                .addOnSuccessListener(barcodes -> {
                    for (Barcode bc : barcodes) {
                        String raw = bc.getRawValue();
                        if (raw != null && (raw.contains("/pair") || raw.startsWith("sonu://") || raw.startsWith("sonulink://") || raw.contains("SonuPair_"))) {
                            if (matched.compareAndSet(false, true)) {
                                Intent res = new Intent();
                                res.putExtra("scanned_pair_url", raw.trim());
                                setResult(RESULT_OK, res);
                                finish();
                                return;
                            }
                        }
                    }
                })
                .addOnCompleteListener(t -> imageProxy.close());
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, @NonNull String[] permissions, @NonNull int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_CAM && grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
            startCamera();
        } else {
            Toast.makeText(this, AppStrings.t(this, "qr_cam_perm_needed"), Toast.LENGTH_LONG).show();
            finish();
        }
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        try {
            if (barcodeScanner != null) barcodeScanner.close();
            if (cameraExecutor != null) cameraExecutor.shutdown();
        } catch (Exception ignored) {
        }
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }
}
