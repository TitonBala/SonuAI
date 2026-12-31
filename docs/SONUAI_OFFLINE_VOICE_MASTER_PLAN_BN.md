# SONUAI আপডেট মাস্টার প্ল্যান — অফলাইন ভয়েস ইঞ্জিন (কান + মুখ) exe-এর ভেতরে ≤ 320 MB

**তারিখ:** 2026-12-16 · **ভিত্তি:** PR #10 (main `3c76bb4`) এর পরের অবস্থা
**মালিকের নির্দেশ:** সিদ্ধান্ত আমার উপর ছেড়ে দেওয়া হয়েছে। শর্ত তিনটি —
(1) বাংলা অবশ্যই থাকবে, (2) সব ফাইল exe-এর ভেতরে, মোট ≤ 320 MB,
(3) robot-এর মতো নয় — মানুষের মতো natural female voice, রাগ/অভিমানসহ emotion।

---

## ০) নেওয়া সিদ্ধান্ত (সংক্ষেপে)

| # | সিদ্ধান্ত | কারণ |
|---|---|---|
| D1 | **বাংলা = ear + mouth দুটোই exe-তে** (অগ্রাধিকার #1) | মাতৃভাষা; মালিকের স্পষ্ট নির্দেশ |
| D2 | **হিন্দি = mouth exe-তে** (female piper int8), ear Phase-2 | App-এর default ভাষা হিন্দি; ear-এর জায়গা বাজেটে নেই |
| D3 | **English = online-first** (Gemini Live + edge-tts fallback); en piper int8 exe-তে **শুধু** যদি exe-diet ≥ 21 MB জায়গা বের করে | Budget hard cap 320 MB; en offline Phase-1.5 |
| D4 | **সব base voice female** (বর্তমান single female voice-এর ধারাবাহিকতা); character ভেদ pitch/speed shaping দিয়ে | 4 character-এর 3 জন female |
| D5 | **Emotion = shaping layer** (গতি + pitch + বিরতি + volume), mood থেকে profile | ছোট মডেলে সত্যিকারের acting মেলে না; shaping-ই budget-এর ভেতরের সেরা পথ |
| D6 | MMS বাতিল (CC-BY-NC license + flat prosody), Kokoro বাতিল (92 MB, বাংলা নেই), Parler বাতিল (torch + ~1.8 GB), IndicF5 বাতিল (1.4 GB, CPU ধীর, English নেই) | যাচাই করা কারণসহ আগের রিপোর্টে |
| D7 | **কাজের ক্রম: আগে পুরনো সমস্যা ঠিক (Phase 0), তারপর voice engine (Phase 1)** | মালিকের নির্দেশ |
| D8 | Version bump / release — মালিকের আলাদা নির্দেশ ছাড়া নয় | Standing rule |

---

## ১) বাজেট হিসাব (hard cap: installer ≤ 320 MB)

বর্তমান exe ≈ 258 MB → voice-এর জন্য headroom ≈ 62 MB।

| Asset | কাজ | Size (raw) | উৎস/যাচাই |
|---|---|---|---|
| tinyasr বাংলা মডেল | কান (bn) | 34.2 MiB | tinyasr official table |
| tinyasr DLL (CI build) | কান runtime | ~5 MB (build-এ মাপা হবে) | Rust `c-api`, x86_64 AVX2 |
| tiny-swara বাংলা INT8 ONNX | মুখ (bn) | 8.64 MB | GitHub repo file listing |
| piper hi_IN-priyamvada INT8 (female) | মুখ (hi) | 21.1 MB | sherpa-onnx release asset |
| Phonemizer (piper-tts dep, shared) | গতি-রূপান্তর | ~12 MB reserve | Phase-1-এ মাপা হবে |
| **Subtotal** | | **~84 MB raw ≈ ~75 MB compressed** | |
| **Exe diet (Phase 0, বাধ্যতামূলক)** | | **≥ 15 MB ছাড়তে হবে** | spec-এর অপ্রয়োজনীয় অংশ অডিট |
| **চূড়ান্ত লক্ষ্য** | | **≈ 318 MB ≤ 320 ✓** | CI-তে size gate (fail হলে build আটকাবে) |

> Diet ব্যর্থ হলে (≥15 MB না মিললে): hi mouth on-demand-এ ঠেলে দিয়ে exe ≤320 রাখা হবে —
> সিদ্ধান্তটা তখন মালিকের কাছে ফিরবে। Cap ভাঙা হবে না।

---

## ২) Phase 0 — আগে পুরনো সমস্যাগুলো ঠিক

### 2.1 🔴 Memory consent (সবচেয়ে বড় সমস্যা)
- **কারণ:** `memory` ও `cloud_memory` দুটোই default OFF এবং wizard-এ কখনো জিজ্ঞাসাই হয়নি →
  auto-extraction চলে না, "মনে রাখো" বললেও তথ্য prompt-এ যায় না।
- **Fix:**
  - `wizard.py`-তে memory অনুমতির ধাপ যোগ (PC calibration dialog-এর first-run offer pattern reuse)।
  - Startup check: consent না দেওয়া থাকলে একবার স্পষ্টভাবে জিজ্ঞাসা (calibration-এর মতো)।
  - Default OFF-ই থাকবে (privacy), কিন্তু **জিজ্ঞাসা হবে**; Settings থেকে যেকোনো সময় বদলানো যাবে।
  - `core/privacy/consent.py` defaults অপরিবর্তিত; শুধু UX ধাপ যোগ।
- **Test:** wizard flow + consent persist + extraction on/off দুই পথেই headless test।

### 2.2 🟠 Emotion — device যাচাইয়ের প্রস্তুতি
- PR #10-এর delivery direction + session reload কোডে আছে; বাকি কানে যাচাই।
- Phase 1-এর emotion profile resolver এই phase-এই তৈরি হবে (`core/voice/emotion_profiles.py`),
  যাতে Live mood (`main.py` `_MOOD_DELIVERY`, valid moods: calm/playful/romantic/strict)
  আর offline profile একই উৎস থেকে আসে।

### 2.3 🟠 Vision — device round-trip
- আসল PC + ফোনে চার source-এর (PC screen/webcam, phone screen, phone camera) যাচাই checklist।
- ছোট fix: camera index দুই জায়গায় (api_keys.json ও profile) — এক source-এ আনা।

### 2.4 🟡 Project agents
- Charter gate থাকবে (নকশাগত); আসল provider দিয়ে গুণমান smoke test (তোমার PC-তে)।
- Video project-এর clarification gate থাকবে।

### 2.5 🟡 `delete_project` orphan cleanup
- `projects.py`-এর `delete_project` এখন registry-only মুছে, workspace ফাইল থাকে।
- Fix: `Desktop/Sonu Projects/<project>` ফোল্ডারও নিরাপদে মোছা (শুধু সেই dir-এর ভেতরে, confirm সহ)।

### 2.6 Exe diet audit (≤320 gate-এর জন্য বাধ্যতামূলক)
- `sonu_ai.spec` বর্তমান output-এর component-ওয়াইজ মাপ (onnxruntime dll-সমূহ, cv2, অপ্রয়োজনীয় model data)।
- লক্ষ্য ≥ 15 MB সাশ্রয়; CI-তে installer size gate: **> 320 MB হলে build FAIL**।

### 2.7 Linux CI flake
- নতুন diagnostic FAILED নাম ছাপে; পরের fail-এই pinpoint হবে। আলাদা কাজ নেই এখন।

---

## ৩) Phase 1 — অফলাইন ভয়েস ইঞ্জিন (সব exe-এর ভেতরে)

### 3.1 কান (ASR) — tinyasr বাংলা
- `core/voice/tinyasr_bridge.py`: ctypes দিয়ে `tinyasr.dll` (CI-তে Rust দিয়ে build, `--features c-api`, x86_64 AVX2)।
- Streaming + built-in Silero VAD → transcript সরাসরি বিদ্যমান text-command পথে
  (typed input-এর একই handling) — Live down হলেও বাংলা শুনবে।
- বাংলা WER 9.9–14.4 (tinyasr table) — Magic Ears-এর চেয়ে ভালো শ্রেণী।
- হিন্দি/English কান Phase-2 (budget); online-এ Gemini Live-ই শোনে।

### 3.2 মুখ (TTS) — female base voices
| ভাষা | Model | Voice | Size |
|---|---|---|---|
| বাংলা | tiny-swara INT8 ONNX | female voice (repo-তে 2 voices — Phase-1-এ নিশ্চিতকরণ) | 8.64 MB |
| হিন্দি | piper hi_IN-priyamvada INT8 | female | 21.1 MB |
| English | piper en_US-amy INT8 (**শর্তাধীন** — diet ≥21 MB পেলে) | female | 21.0 MB |

- Engine: `core/voice/offline_tts.py` — piper-tts (onnxruntime, exe-তে আছেই) + tiny-swara adapter।
- Fallback chain (`core/voice/voice_manager.py`):
  **Gemini Live (online) → Offline TTS (exe) → edge-tts (online) → text-only**।
- বর্তমান edge-tts (`core/studio/media_apk_engine.py`) media কাজের জন্যই থাকবে।

### 3.3 Emotion shaping layer (`core/voice/emotion_profiles.py`)
Mood → profile → (speed ×, pitch %, pause ×, volume):
| Mood (app) | Offline profile | Speed | Pitch | Pause | Volume |
|---|---|---|---|---|---|
| playful | happy | 1.12× | +12% | 0.8× | 1.05 |
| romantic | romantic | 0.92× | +5% | 1.3× | 0.95 |
| calm | calm | 0.95× | +2% | 1.1× | 1.0 |
| strict | **angry (রাগ)** | 1.18× | +8% | 0.7× | 1.15 |
| calm + girlfriend/sister | **sulky (অভিমান)** | 0.88× | −8% | 1.6× | 0.9 |
| sad (extended) | sad | 0.85× | −10% | 1.5× | 0.9 |

- বাস্তবায়ন: piper-এর length_scale (speed) + waveform resampling (pitch, ≤±12% — chipmunk এড়াতে) +
  sentence ভাগ করে mood অনুযায়ী নীরবতা সন্নিবেশ (পর্ব/বিরতি)।
- সৎ সীমা: এটা acting নয়, shaping — কিন্তু mood শুনে বোঝা যাবে, একঘেয়ে robotic লাগবে না।

### 3.4 Character অনুযায়ী ভয়েস
| Character | Base | Pitch offset | Speed | মন্তব্য |
|---|---|---|---|---|
| girlfriend | female | +4% | 0.95× | romantic default |
| sister | female | +2% | 1.0× | — |
| daughter | female | +10% | 1.05× | তরুণ শোনাতে |
| bestfriend | female base | −10% | 1.05× | crude হলেও আলাদা; পুরুষ hi voice Phase-2 |

### 3.5 Build ও packaging
- `sonu_ai.spec`: voice assets → `datas` (line ~98-এর বিদ্যমান pattern), `tinyasr.dll` → `binaries`,
  piper-tts hiddenimports; license/NOTICE ফাইল (tinyasr Apache-2.0) bundle-এ।
- Windows installer CI: Rust toolchain ধাপ + tinyasr DLL build + size gate ≤ 320 MB।
- Model download runtime-এ **নেই** — সব exe/instal­ler-এর ভেতরে (মালিকের শর্ত)।

### 3.6 tiny-swara adapter ঝুঁকি (সৎ নোট)
- tiny-swara-এর ONNX input format repo থেকে যাচাই করতে হবে Phase-1-এর প্রথম কাজে।
- Piper-format না হলে নিজস্ব adapter লিখতে হবে (খরচ: ছোট)।
- ব্যর্থ হলে contingency: বাংলা মুখ = EchoBharat FastPitch on-demand (~119 MB download,
  exe অপরিবর্তিত) — গুণমান সেরা, pitch_bias দিয়ে emotion-ও native। সিদ্ধান্ত গেট Phase-1 মাঝামাঝি।

### 3.7 Tests
- Unit: emotion profile resolver, pitch/speed shaping, fallback chain, consent flows।
- Sandbox smoke: Linux-এ hi/bn synth (মান যাচাই নয়, শুধু pipeline)।
- CI: Windows DLL load test + installer ≤ 320 MB gate।
- Manual ear-test matrix (তোমার PC): 3 ভাষা × 6 emotion × 4 character-এর sample তালিকা।

---

## ৪) Phase 2 — আপগ্রেড পথ (পরে, budget অনুযায়ী)

1. **বাংলা মুখের গুণমান upgrade:** tiny-swara robotic হলে FastPitch bn on-demand (~119 MB)।
2. **হিন্দি + English কান:** tinyasr hi (30.4) + en (31.9) — diet ≥ 65 MB পেলেই bundle, নইলে on-demand।
3. **English মুখ:** en piper INT8 (21 MB) — diet পেলেই Phase-1.5 হিসেবে exe-তে।
4. **পুরুষ voice:** hi piper rohan/pratham (int8 ~21 MB) bestfriend-এর জন্য — diet সাপেক্ষে।

---

## ৫) যাচাই গেট (তোমার আসল PC + ফোনে)

- [ ] Memory consent: wizard-এ প্রশ্ন দেখা যায়, হ্যাঁ বললে agent মনে রাখে, prompt-এ তথ্য যায়
- [ ] Emotion (Live): mic-এ mood বদলে prosody-এর পার্থক্য শোনা যায়
- [ ] Emotion (offline): happy / romantic / calm / রাগ / অভিমান — পাঁচটি আলাদা শোনায়
- [ ] বাংলা offline: airplane mode-এ বললে শোনে (tinyasr), উত্তর বাংলায় বলে (tiny-swara) — robotic কিনা রায়
- [ ] হিন্দি offline: উত্তর হিন্দিতে বলে, female voice
- [ ] Vision: PC screen / webcam / phone screen / phone camera — চারটিতেই আসল উত্তর
- [ ] Project: একবার বললেই কাজ শুরু; delete করলে ফোল্ডারও মোছে
- [ ] Installer: মাপ ≤ 320 MB, clean Windows-এ launch হয়

## ৬) ঝুঁকি ও সীমাবদ্ধতা (লুকানোর কিছু নেই)

1. tiny-swara-এর মান অযাচাই — সম্ভবত সবচেয়ে দুর্বল অংশ; FastPitch contingency প্রস্তুত।
2. Piper emotion = shaping, প্রকৃত acting নয় (budget-এর বাস্তবতা)।
3. Phase-1-এ offline কান শুধু বাংলা; হিন্দি/English শুনতে online লাগবে।
4. tinyasr DLL Windows AVX2 build তোমার CPU-তে যাচাই লাগবে (CI + তোমার PC)।
5. Phonemizer footprint অনুমান — build-এ মেপে budget মেলানো হবে, না মিললে §1-এর নিয়ম।

## ৭) কাজের ক্রম

```
Phase 0 (সমস্যা সমাধান + diet)
  → Phase 1 (voice engine exe-তে + emotion shaping)
  → CI (Windows build + ≤320 gate)
  → তোমার device যাচাই (গেট §5)
  → প্রয়োজনে Phase 2 (bn upgrade / hi-en ear)
```
প্রতিটি ধাপের শেষে test ফলাফল তোমাকে জানানো হবে। Version/release তোমার নির্দেশ ছাড়া নয়।
