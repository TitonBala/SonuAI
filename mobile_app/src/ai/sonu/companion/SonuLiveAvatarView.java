package ai.sonu.companion;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.BitmapShader;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.graphics.Shader;
import android.view.View;

/**
 * 60 FPS Hardware-Accelerated Live Animated Sonu AI Avatar View (v2.5.0).
 * Supports Master Agent Power ON/OFF standby state, live voice waveform rings, and connection status dot.
 */
public class SonuLiveAvatarView extends View {
    private final Paint ringPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint glowPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint avatarPaint = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.FILTER_BITMAP_FLAG);
    private final Paint dotPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Matrix shaderMatrix = new Matrix();

    private Bitmap avatarBitmap;
    private BitmapShader avatarShader;
    private float phase = 0f;
    private boolean connected = false;
    private boolean voiceActive = false;
    private boolean agentEnabled = true;

    public SonuLiveAvatarView(Context ctx) {
        super(ctx);
        ringPaint.setStyle(Paint.Style.STROKE);
        glowPaint.setStyle(Paint.Style.FILL);
        dotPaint.setStyle(Paint.Style.FILL);
        try {
            int resId = ctx.getResources().getIdentifier("sonu_avatar_master", "drawable", ctx.getPackageName());
            if (resId != 0) {
                avatarBitmap = BitmapFactory.decodeResource(ctx.getResources(), resId);
                if (avatarBitmap != null) {
                    avatarShader = new BitmapShader(avatarBitmap, Shader.TileMode.CLAMP, Shader.TileMode.CLAMP);
                    avatarPaint.setShader(avatarShader);
                }
            }
        } catch (Exception ignored) {
        }
    }

    public void setLiveState(boolean isConnected, boolean isVoiceActive) {
        setLiveState(isConnected, isVoiceActive, this.agentEnabled);
    }

    public void setLiveState(boolean isConnected, boolean isVoiceActive, boolean isAgentEnabled) {
        this.connected = isConnected && isAgentEnabled;
        this.voiceActive = isVoiceActive && isAgentEnabled;
        this.agentEnabled = isAgentEnabled;
        postInvalidateOnAnimation();
    }

    @Override
    protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        int w = getWidth();
        int h = getHeight();
        if (w <= 0 || h <= 0) return;

        float cx = w * 0.5f;
        float cy = h * 0.5f;
        float maxR = Math.min(w, h) * 0.46f;
        float coreR = maxR * 0.76f;

        if (agentEnabled) {
            phase += voiceActive ? 0.13f : 0.045f;
            if (phase > 628f) phase -= 628f;
        }

        // Outer breathing aura & speaking waveform rings
        int primaryColor = !agentEnabled
                ? Color.parseColor("#475569")
                : (voiceActive ? Color.parseColor("#38BDF8") : Color.parseColor("#F472B6"));
        int rings = agentEnabled ? 3 : 1;
        for (int i = 0; i < rings; i++) {
            float wave = agentEnabled ? (float) Math.sin(phase + i * 1.4f) : 0f;
            float r = coreR + (maxR - coreR) * (0.32f + 0.24f * i + (voiceActive ? 0.18f * Math.abs(wave) : 0.06f * wave));
            int alpha = !agentEnabled ? 55 : (voiceActive ? (135 - i * 36) : (72 - i * 20));
            ringPaint.setColor(primaryColor);
            ringPaint.setAlpha(Math.max(18, alpha));
            ringPaint.setStrokeWidth(voiceActive ? 4.2f : 2.5f);
            canvas.drawCircle(cx, cy, r, ringPaint);
        }

        // Soft backdrop behind portrait
        glowPaint.setColor(Color.parseColor("#24122E"));
        canvas.drawCircle(cx, cy, coreR, glowPaint);

        // Draw crisp circular Sonu Avatar
        if (avatarBitmap != null && avatarShader != null) {
            float diameter = coreR * 2f;
            float scale = Math.max(diameter / avatarBitmap.getWidth(), diameter / avatarBitmap.getHeight());
            shaderMatrix.reset();
            shaderMatrix.setScale(scale, scale);
            shaderMatrix.postTranslate(cx - (avatarBitmap.getWidth() * scale) * 0.5f,
                    cy - (avatarBitmap.getHeight() * scale) * 0.5f);
            avatarShader.setLocalMatrix(shaderMatrix);
            avatarPaint.setAlpha(agentEnabled ? 255 : 135);
            canvas.drawCircle(cx, cy, coreR - 2f, avatarPaint);
        }

        // Inner crisp border ring
        ringPaint.setColor(!agentEnabled
                ? Color.parseColor("#64748B")
                : (connected ? Color.parseColor("#10B981") : Color.parseColor("#F472B6")));
        ringPaint.setAlpha(235);
        ringPaint.setStrokeWidth(4.5f);
        canvas.drawCircle(cx, cy, coreR - 1.5f, ringPaint);

        // Live status indicator dot at bottom-right of avatar
        float dotX = cx + coreR * 0.69f;
        float dotY = cy + coreR * 0.69f;
        dotPaint.setColor(Color.parseColor("#120C16"));
        canvas.drawCircle(dotX, dotY, maxR * 0.13f, dotPaint);
        dotPaint.setColor(!agentEnabled
                ? Color.parseColor("#EF4444")
                : (connected ? Color.parseColor("#10B981") : Color.parseColor("#F59E0B")));
        canvas.drawCircle(dotX, dotY, maxR * 0.092f, dotPaint);

        if (isAttachedToWindow() && agentEnabled) {
            postInvalidateDelayed(voiceActive ? 32L : 65L);
        }
    }
}
