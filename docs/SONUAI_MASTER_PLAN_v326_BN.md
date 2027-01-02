# SonuAI Master Plan — v3.2.6 আপডেট (2026-12-16)

সম্পূর্ণ voice-operated "vibe agent"-এর জীবন্ত পরিকল্পনা। প্রতিটা release-এর
পর এই ফাইল আপডেট করা হয়। আগের প্ল্যানগুলো (v2.7.6 সিরিজ, v3.2.3, v3.2.4,
v3.2.5) ইতিহাস হিসেবে থাকে।

## 1. লক্ষ্য
কম্পিউটার নিয়ন্ত্রণ থেকে শুরু করে সব project, সব app (WhatsApp / Telegram /
Facebook / Messenger / Instagram), message পাঠানো, post করা — **সবকিছু শুধু
মুখের কথায়, এক উচ্চারণেই** সম্পন্ন হবে। Agent-এর চোখ (screen), কান (mic)
আর মুখ (voice) সবসময় খোলা — online হোক বা offline।

## 2. স্থায়ী নিয়ম (Invariants — কখনো ভাঙা যাবে না)
1. **একটাই core memory** — online আর offline দুটোই একই store
   (`memory/memory_manager`: long_term.json + lifelong DB) পড়ে ও লেখে।
   বলা মাত্রই সেখানে save হয়; ভবিষ্যতের সব কথা সেই memory থেকেই বলা হয়।
   আলাদা online/offline memory কখনো তৈরি হবে না।
2. **Vibe mode সবসময় ON (default)** — "vibe coding চালু করো" বলার দরকার নেই।
   প্রতিটা কমান্ডই one-shot brief: online-এ সাথে সাথে execute, offline-এ
   কাজের brief queue হয়ে connection ফিরলেই auto-fire। সাধারণ chat offline-এও
   সাথে সাথে উত্তর পায় (offline brain)।
3. **তিনটি ভাষা: বাংলা / हिन्दी / English** — **default সবসময় Hindi**
   (সব subsystem-এর fallback একটাই: hi)। User স্পষ্টভাবে ভাষা বদলালে সেই
   পছন্দই default হয় (language lock); script-সত্য TTS engine বাছে, তাই
   বাংলা লেখা Hindi voice-এ পড়া হয় না।
4. **Character + emotion voice দুই জায়গায়ই সমান** — online (Live delivery
   direction) আর offline (emotion profiles: romantic ধীরে/নরম, sulky আস্তে,
   sad সবচেয়ে ধীর) দুটোই একই `_character_runtime_style` উৎস থেকে চলে।
5. **কোনো local LLM নয়, কোনো playwright/mediapipe নয়** — agent সবসময়
   হালকা (CI cap: main-এ 400 MiB, absolute 416 MiB)। **মালিকের সিদ্ধান্ত
   (2026-12-16): এই তিনটি স্থায়ীভাবে বাদ** — lightweight-ই মূল নিয়ম।
6. **Additive fix only** — আগের fix কখনো ভাঙা যাবে না; প্রতিটা পরিবর্তনের পর
   full suite 100% green, তারপরেই version bump।

## 3. যাচাইকৃত সম্পূর্ণ (v3.2.6 পর্যন্ত, code + hermetic tests)
- **Tools:** 72/72 declared tool-এর handler আছে (permanent coverage test;
  `self_check` সহ)।
- **কান:** wake word launch-এই autostart; offline wake unmute+confirm;
  adaptive offline ear (bn/hi/en tinyASR staged); **native models এখন
  per-language cache** — ভাষা বদলালেও reload নেই (v3.2.6, P3 latency);
  voice status তিন কানই probe করে; Live STT + language lock।
- **মুখ:** Live voice (mood/mode delivery) + offline piper (bn **FP32**
  rasa — int8 কখনোই আগে বাছা হয় না) / hi / en ও tiny-swara (BF/BM),
  script-সত্য engine selection, per-sentence prosody, loudness
  normalize, pitch dead-zone।
- **চোখ:** live screen-frame loop + `screen_process`/`camera_vision`
  (VISION RULE prompt-এ)।
- **Memory:** এক store; rolling দুই পথেই persist + restart restore;
  queued vibe brief save/restore; online structured extraction;
  offline rule-based local extraction + reconnect backfill; prompt-এ
  merged memory (active জেতে, global fill, profile শেষে)।
- **Project one-shot:** spoken/typed brief → matching project auto-build
  → team execution (PROJECT RULE + spoken-vibe recovery)।
- **Apps:** connected_app (QR integer render, decode round-trip যাচাইকৃত;
  **taskbar icon সব পথেই timed WM_SETICON** — blocking SendMessageW নেই,
  v3.2.6), send_message (bn+hi alias, firewall, dedup), social_post_agent
  (preview → অনুমতি → publish), gmail, mobile_control,
  computer_control, YouTube (**adaptive 1080 proxy এখন muxed 360-এর
  বদলে অগ্রাধিকার পায় যখন ffmpeg থাকে** — bundled imageio-ffmpeg;
  audio-only fallback সহ, v3.2.6)।
- **Safety:** loop guard, social gate, confirmation tokens, injection
  taint — দুই dispatch পথেই কেন্দ্রীয়ভাবে; `self_check` Risk.LOW।

## 4. v3.2.6 সংশোধন — plan-এর বাকি code-পাশের কাজ শেষ
v3.2.5 plan-এর বাকি ছিল P1 (device), P3 (tuning/watch)। Code দিয়ে করা
যায় এমনগুলো সম্পন্ন (device-নির্ভর মান ছাড়া):
1. **tinyASR per-language model cache** (P3 latency): single-slot cache
   ভাষা বদলালেই model free+reload করত; এখন তিন ভাষার handle process
   lifetime cache, language-list + VAD path memoised। Fake-native-lib
   probe দিয়ে যাচাই: ২ load, ০ free, switch-back reuse।
2. **Voice status তিন কান:** bn/en-এর বদলে bn+hi+en probe — Hindi
   default-এর সাথে সামঞ্জস্যপূর্ণ রিপোর্ট (`self_check` সহ)।
3. **YouTube picker quality:** innertube-এর 360p muxed থাকলেই 1080p
   adaptive উপেক্ষা হত। এখন adaptive strictly taller + ffmpeg সত্যিই
   থাকলে proxy জেতে; না থাকলে muxed file (playback ভাঙে না);
   audio-only হলে best audio file। Pinned 720-single আচরণ অপরিবর্তিত।
4. **Taskbar icon blocking send:** dedicated-app পথে plain SendMessageW
   রয়ে গিয়েছিল (GUI thread busy হলে worker wedge) — timed
   `_send_seticon` (SMTO_ABORTIFHUNG 1.5s) সব পথে একীভূত।

## 5. বাকি কাজ (Remaining)
### P1 — Device verification (মালিকের পরীক্ষা বাকি; code যাচাইকৃত)
Code-পাশে আর কোনো পরিচিত বাগ/বাদ নেই (v3.2.5 + v3.2.6 audit)। বাকি
শুধু আসল device যাচাই — shortcut: প্রথমে **"সব চেক করো"**, তারপর
section 6 checklist:
1. আসল mic-এ offline hearing (bn/hi/en), AGC আচরণ।
2. WhatsApp/Telegram QR আসল account দিয়ে scan + login।
3. Facebook/Messenger/Telegram-এ আসল message (guard অনুমতি সহ)।
4. Facebook/Instagram post আসল publish (preview → অনুমতি → post)।
5. Screen vision-এর আসল accuracy।
6. YouTube আসল video playback (এখন adaptive-first পথ সহ)।
7. App icon/taskbar-এ আলাদা entry (timed WM_SETICON সব পথে)।
8. এক উচ্চারণে project build আসল run।
9. Unified memory restart টেস্ট।
10. Character বদলে online/offline দুই voice-এ একই feel।

### P2 — মালিকের সিদ্ধান্তে স্থায়ীভাবে বাদ (2026-12-16)
1. **Local LLM** — বাদ (rule-based extraction + backfill-ই পথ)।
2. **Playwright browser deep automation** — বাদ (system browser
   fallback + computer_control চলে)।
3. **mediapipe holistic beauty** — বাদ (YuNet fallback চলে)।
bn FP32 voice-ই থাকবে (int8 harsh/buzzy)।

### P3 — Enhancement backlog (device feedback নির্ভর, কোড প্রস্তুত)
1. a3 CI timeout budget পর্যবেক্ষণ (বর্তমান 300s)।
2. Per-language offline latency/quality tuning — model-cache latency
   ঠিক হয়েছে (v3.2.6); মানের tuning real-mic feedback অনুযায়ী
   (constants এক জায়গায়: `actions/wake_word.py` DETECT_THRESHOLD,
   adaptive VAD clamp)।
3. Wake-word sensitivity tuning — একইভাবে (বর্তমান 0.6; `self_check`
   রিপোর্টে দেখা যায়)।
সম্পন্ন: reconnect backfill, prompt merge (v3.2.4), re-verification
audit (v3.2.5), cache/status/picker/icon (v3.2.6)।

## 6. Device test checklist (প্রতিটা দাবি অনুযায়ী)
0. "সব চেক করো" বলো → self_check রিপোর্ট ✅? ⚠️ লাইনটা জানাও।
1. কোনো vibe phrase ছাড়াই: "একটা ক্যালকুলেটর অ্যাপ বানাও" → সাথে সাথে শুরু?
2. Internet বন্ধ: একই brief → queue → restart → internet চালু → auto শুরু?
3. Internet বন্ধে সাধারণ chat → সাথে সাথে উত্তর?
4. Hindi/English-এ offline কথা → শোনে ও উত্তর দেয়? ভাষা বদলে বদলে
   বললেও শুনতে দেরি হয় না তো (model cache)?
5. "আমার নাম রহিম, বয়স ২৫" (offline) → restart → দুটোই recall হয়?
6. "স্ক্রিনে কী আছে দেখো" → online-এ সত্যিকারের screen দেখে বলে?
7. Character বদলে offline voice ধীরে/আস্তে/romantic শোনায়?
8. WhatsApp/Telegram QR scan → login? "হাই পাঠাও" → অনুমতির পর যায়?
9. "ফেসবুকে পোস্ট করো" → preview → অনুমতি → post?
10. YouTube play — ছবির মান ভালো তো (360p আটকে নেই তো)? টাস্কবারে
    প্রতিটা Sonu app-এর আলাদা icon/entry, window আটকে যায় না তো?

## 7. Release process (স্থায়ী)
1. Additive পরিবর্তন + targeted tests।
2. Full suite 100% green → তারপরেই version bump (কোনো ব্যতিক্রম নেই)।
3. Bump-এর পর আবার full suite 100%।
4. PR → Windows/Linux/Android CI সবুজ → merge → main CI + artifact
   size/PE যাচাই।
5. এই master plan আপডেট (status + বাকি কাজ)।
