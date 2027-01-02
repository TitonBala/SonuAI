# SonuAI Master Plan — v3.2.3 আপডেট (2026-12-16)

সম্পূর্ণ voice-operated "vibe agent"-এর জীবন্ত পরিকল্পনা। প্রতিটা release-এর
পর এই ফাইল আপডেট করা হয়। আগের প্ল্যানগুলো (v2.7.6 সিরিজ) ইতিহাস হিসেবে থাকে।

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
5. **কোনো local LLM নয়** — project হালকা রাখতে হবে (CI cap: main-এ
   400 MiB, absolute 416 MiB)। ভারী জিনিস যোগ হলে graceful fallback সহ।
6. **Additive fix only** — আগের fix কখনো ভাঙা যাবে না; প্রতিটা পরিবর্তনের পর
   full suite 100% green, তারপরেই version bump।

## 3. যাচাইকৃত সম্পূর্ণ (v3.2.2 পর্যন্ত, code + hermetic tests)
- **Tools:** 71/71 declared tool-এর handler আছে (permanent coverage test)।
- **কান:** wake word launch-এই autostart; offline wake unmute+confirm;
  adaptive offline ear (bn/hi/en tinyASR staged); Live STT + language lock।
- **মুখ:** Live voice (mood/mode delivery) + offline piper (bn FP32 rasa /
  hi / en) ও tiny-swara (BF/BM character switch), per-sentence prosody,
  loudness normalize, pitch dead-zone।
- **চোখ:** live screen-frame loop + `screen_process`/`camera_vision`
  ("না দেখে আন্দাজ নয়" নিয়ম prompt-এ)।
- **Memory:** এক store; rolling conversation দুই পথেই record+persist
  (v3.2.2-তে offline immediate persist যোগ); queued vibe brief core
  memory-তে save/restore; online structured fact extraction।
- **Project one-shot:** spoken/typed brief → matching project auto-build →
  team execution; Live-কেও একই turn-এ `project_manager(build)` ডাকতে হয়
  (prompt PROJECT RULE + spoken-vibe recovery directive)।
- **Apps:** connected_app (WA/TG/FB/Messenger/Insta window + WA/TG QR),
  send_message (বাংলা alias সহ), social_post_agent (preview → অনুমতি →
  publish), gmail, mobile_control, computer_control (click/type/keys)।
- **Safety:** loop guard, social instruction gate, confirmation tokens,
  prompt-injection taint guard — সব tool dispatch-ই এদের মধ্য দিয়ে যায়।

## 4. v3.2.3 সংশোধন — default-language unification
Core chain-এ default আগেই Hindi ছিল (`user_profile.DEFAULT_LANG`,
`_current_live_language`, `core/live_language`)। এই রাউন্ডে বাকি
bn/en-default পকেটগুলো এক লাইনে আনা হয়েছে:
- `offline_brain._lang_code(None)` → "en" ছিল → **"hi"**।
- `offline_tts.normalize_lang("")` → garbage code → **"hi"** validate।
- `tinyasr_bridge` (available/diagnose/transcribe) default "bn" → **"hi"**।
- `voice_manager` (ear_available/hear) default "bn" → **"hi"**।
- Offline ear-এর fallback (`_transcribe_offline_segment`) "bn" → **"hi"**;
  `_offline_speak`-এ খালি lang হলে "hi" (কখনোই নীরব নয়)।
Explicit choice (profile-এ সেট করা bn/en) আগের মতোই সম্মানিত হয়।

## 5. বাকি কাজ (Remaining)
### P1 — Device verification (মালিকের পরীক্ষা বাকি; code ঠিক আছে)
1. আসল mic-এ offline hearing-এর মান (bn/hi/en তিন ভাষায়), AGC আচরণ।
2. WhatsApp/Telegram QR আসল account দিয়ে scan + login।
3. Facebook/Messenger/Telegram-এ আসল message পাঠানো (guard অনুমতি সহ)।
4. Facebook/Instagram post আসল publish (preview → অনুমতি → post)।
5. Screen vision-এর আসল accuracy ("স্ক্রিনে কী আছে" → সঠিক উত্তর?)।
6. YouTube আসল video playback (innertube পথে)।
7. App icon/taskbar-এ আলাদা entry (v3.0.0 থেকে device-confirm বাকি)।
8. এক উচ্চারণে project build আসল run (spoken brief → সম্পন্ন)।
9. Unified memory restart টেস্ট (offline কথা → restart → online recall)।
10. Character বদলে online/offline দুই voice-এ একই feel।

### P2 — Design সিদ্ধান্ত (মালিকের সিদ্ধান্ত দরকার; কোডে এখন সীমাবদ্ধতা)
1. **Offline fact extraction:** structured তথ্য তোলা এখন online-only
   (provider-based)। Local LLM ছাড়া offline-এ verbatim rolling log +
   explicit "মনে রাখো" store-ই একমাত্র উপায় — নিয়ম অনুযায়ী এটাই থাকবে,
   যদি না মালিক local LLM-এর অনুমতি দেন (project ভারী হবে)।
2. **Screen understanding offline:** একই কারণে online-only; capture local।
3. **Browser deep automation:** size-এর জন্য বাদ দেওয়া (system browser
   fallback আছে)। ফেরত চাইলে +~100 MB — cap adjust লাগবে।
4. **Holistic beauty landmarks (mediapipe):** বাদ দেওয়া; YuNet fallback
   চলে। ফেরত চাইলে +~40 MB।
5. **bn voice int8:** −47 MB, কিন্তু device report অনুযায়ী harsh/buzzy —
   emotional priority অনুযায়ী FP32-ই থাকবে বলে ধরা হয়েছে।

### P3 — Enhancement backlog (কাজের সুযোগ, জরুরি নয়)
1. Reconnect-এর পর rolling tail থেকে fact backfill extraction।
2. Prompt injection-এ cross-character shared facts merge (এখন active
   file + global mirror; tool search দুটোই merge করে)।
3. a3 CI timeout budget পর্যবেক্ষণ (বর্তমান 300s)।
4. Per-language offline latency/quality tuning (real-mic feedback অনুযায়ী)।
5. Wake-word sensitivity tuning (device feedback অনুযায়ী)।

## 6. Device test checklist (প্রতিটা দাবি অনুযায়ী)
1. কোনো vibe phrase ছাড়াই: "একটা ক্যালকুলেটর অ্যাপ বানাও" → সাথে সাথে শুরু?
2. Internet বন্ধ: একই brief → queue confirm → app restart → internet চালু →
   auto শুরু?
3. Internet বন্ধে সাধারণ chat ("একটা গান বাজাও") → সাথে সাথে উত্তর?
4. Hindi/English-এ offline কথা → শোনে ও উত্তর দেয়? (নতুন hi/en ear)
5. "আমার নাম রহিম মনে রাখো" (offline) → restart → "আমার নাম কী" (online)?
6. "স্ক্রিনে কী আছে দেখো" → সত্যিকারের screen দেখে বলে?
7. Character বদলে offline voice ধীরে/আস্তে/romantic শোনায়?
8. WhatsApp/Telegram QR scan → login? "হাই পাঠাও" → guard অনুমতির পর যায়?
9. "ফেসবুকে পোস্ট করো" → preview → অনুমতি → post?
10. YouTube play চলে? টাস্কবারে প্রতিটা Sonu app-এর আলাদা icon/entry?

## 7. Release process (স্থায়ী)
1. Additive পরিবর্তন + targeted tests।
2. Full suite 100% green → তারপরেই version bump (কোনো ব্যতিক্রম নেই)।
3. Bump-এর পর আবার full suite 100%।
4. PR → Windows/Linux/Android CI সবুজ → merge → main CI + artifact
   size/PE যাচাই।
5. এই master plan আপডেট (status + বাকি কাজ)।
