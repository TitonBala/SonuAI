# SonuAI Master Plan — v3.2.5 আপডেট (2026-12-16)

সম্পূর্ণ voice-operated "vibe agent"-এর জীবন্ত পরিকল্পনা। প্রতিটা release-এর
পর এই ফাইল আপডেট করা হয়। আগের প্ল্যানগুলো (v2.7.6 সিরিজ, v3.2.3, v3.2.4)
ইতিহাস হিসেবে থাকে।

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
   (2026-12-16): এই তিনটি এখন স্থায়ীভাবে বাদ** — lightweight-ই মূল নিয়ম।
6. **Additive fix only** — আগের fix কখনো ভাঙা যাবে না; প্রতিটা পরিবর্তনের পর
   full suite 100% green, তারপরেই version bump।

## 3. যাচাইকৃত সম্পূর্ণ (v3.2.5 পর্যন্ত, code + hermetic tests)
- **Tools:** 72/72 declared tool-এর handler আছে (permanent coverage test;
  `self_check` সহ)।
- **কান:** wake word launch-এই autostart; offline wake unmute+confirm;
  adaptive offline ear (bn/hi/en tinyASR staged, CI-তে তিনটি ear-ই);
  Live STT + language lock।
- **মুখ:** Live voice (mood/mode delivery) + offline piper (bn **FP32**
  rasa — int8 কখনোই আগে বাছা হয় না, v3.2.5-এ preference order ঠিক) /
  hi / en ও tiny-swara (BF/BM character switch), script-সত্য engine
  selection (`_offline_speak`), per-sentence prosody, loudness
  normalize, pitch dead-zone।
- **চোখ:** live screen-frame loop + `screen_process`/`camera_vision`
  (VISION RULE prompt-এ: tool ছাড়া visual content আন্দাজ নয়)।
- **Memory:** এক store; rolling conversation দুই পথেই record+persist,
  restart-এ prior tail ফিরে আসে (consent-gated); queued vibe brief
  save/restore; online structured fact extraction; offline rule-based
  local extraction (v3.2.4) + reconnect backfill (v3.2.4); prompt-এ
  merged memory (active জেতে, global fill, profile শেষে)।
- **Project one-shot:** spoken/typed brief → matching project auto-build
  (title/ref resolution + ২০s cooldown, v3.2.5-এ behaviour যাচাই) →
  team execution; Live-কেও একই turn-এ `project_manager(build)` ডাকতে হয়
  (prompt PROJECT RULE + spoken-vibe recovery directive)।
- **Apps:** connected_app (WA/TG/FB/Messenger/Insta window + WA/TG QR —
  integer-module render, decode round-trip যাচাইকৃত), send_message
  (বাংলা + **Hindi (v3.2.5)** alias, schedule firewall, dedup guard),
  social_post_agent (preview → অনুমতি token → publish, social gate),
  gmail, mobile_control, computer_control (click/type/keys), YouTube
  innertube fallback (ANDROID client, direct URL)।
- **Safety:** loop guard, social instruction gate (৩ lock), confirmation
  tokens, prompt-injection taint guard — দুই dispatch পথেই (`_dispatch_tool`
  + `_execute_tool`) কেন্দ্রীয়ভাবে প্রযোজ্য, যাচাইকৃত। `self_check`
  Risk.LOW read-only diagnostics।

## 4. v3.2.5 সংশোধন — plan re-verification audit
মালিকের নির্দেশে পুরো plan আবার behaviour ধরে ধরে যাচাই করা হয়েছে
(QR decode round-trip, auto-start resolve/cooldown, rolling restart
restore, দুই dispatch safety, script-truth TTS, character parity এক
উৎস, CI ear staging + caps, a3 300s budget)। **সব দাবি সঠিক পাওয়া
গেছে**, চারটি বাগ/ফাঁক মিলেছে ও ঠিক হয়েছে:
1. **Extractor multi-fact garbage:** এক উচ্চারণে একাধিক fact-এ বাকির
   অংশ value-তে ঢুকে যেত ("…Dhaka and I work as a teacher" → city)।
   এখন conjunction/pronoun boundary-তে capture কাটে।
2. **Hindi platform alias অনুপস্থিত:** send_message-এ বাংলা alias ছিল,
   Hindi (व्हाट्सएप/टेलीग्राम/मैसेंजर/इंस्टाग्राम/फेसबुक) ছিল না — যোগ করা হয়েছে।
3. **bn int8-এর অগ্রাধিকার:** candidate order-এ int8 আগে ছিল — FP32
   সিদ্ধান্তের বিপরীত। এখন FP32 সবসময় জেতে, int8 শুধু last fallback
   (packaged আচরণ অপরিবর্তিত — CI FP32-ই stage করে)।
4. **`self_check` probe leftover অযাচাইকৃত:** forget ব্যর্থ হলে junk
   note থেকে যেত নীরবে। এখন cleanup যাচাই করে রিপোর্টে সতর্ক করে।

## 5. বাকি কাজ (Remaining)
### P1 — Device verification (মালিকের পরীক্ষা বাকি; code যাচাইকৃত)
Shortcut: প্রথমে **"সব চেক করো"** (`self_check` রিপোর্ট), তারপর
section 6 checklist ধরে আসল device যাচাই:
1. আসল mic-এ offline hearing-এর মান (bn/hi/en), AGC আচরণ (adaptive
   endpoint code যাচাইকৃত; মান device-নির্ভর)।
2. WhatsApp/Telegram QR আসল account দিয়ে scan + login (render
   decode round-trip sandbox-এ যাচাইকৃত)।
3. Facebook/Messenger/Telegram-এ আসল message (guard অনুমতি সহ)।
4. Facebook/Instagram post আসল publish (preview → অনুমতি → post)।
5. Screen vision-এর আসল accuracy।
6. YouTube আসল video playback (innertube পথ)।
7. App icon/taskbar-এ আলাদা entry (v3.0.0 থেকে device-confirm বাকি)।
8. এক উচ্চারণে project build আসল run (auto-start code যাচাইকৃত)।
9. Unified memory restart টেস্ট (restore code যাচাইকৃত)।
10. Character বদলে online/offline দুই voice-এ একই feel (এক উৎস যাচাইকৃত)।

### P2 — মালিকের সিদ্ধান্তে স্থায়ীভাবে বাদ (2026-12-16)
নিচের তিনটি **বাদ** — lightweight মূল নিয়মই থাকবে:
1. **Local LLM** — বাদ (rule-based extraction + backfill-ই পথ)।
2. **Playwright browser deep automation** — বাদ (system browser
   fallback + computer_control চলে)।
3. **mediapipe holistic beauty** — বাদ (YuNet fallback চলে)।
bn FP32 voice-ই থাকবে (int8 harsh/buzzy)।

### P3 — Enhancement backlog (বাকি, device feedback নির্ভর)
1. a3 CI timeout budget পর্যবেক্ষণ (বর্তমান 300s, v3.2.5-এ যাচাইকৃত)।
2. Per-language offline latency/quality tuning — `self_check` রিপোর্ট +
   real-mic feedback অনুযায়ী (constants এক জায়গায়)।
3. Wake-word sensitivity tuning — একইভাবে (বর্তমান
   `actions/wake_word.py` DETECT_THRESHOLD = 0.6)।
সম্পন্ন: reconnect backfill (v3.2.4), prompt shared-facts merge (v3.2.4)।

## 6. Device test checklist (প্রতিটা দাবি অনুযায়ী)
0. "সব চেক করো" বলো → self_check রিপোর্টে ears/mouth/memory/screen/wake/
   connection ✅? ⚠️ লাইনটা জানাও।
1. কোনো vibe phrase ছাড়াই: "একটা ক্যালকুলেটর অ্যাপ বানাও" → সাথে সাথে শুরু?
2. Internet বন্ধ: একই brief → queue confirm → app restart → internet চালু →
   auto শুরু?
3. Internet বন্ধে সাধারণ chat ("একটা গান বাজাও") → সাথে সাথে উত্তর?
4. Hindi/English-এ offline কথা → শোনে ও উত্তর দেয়?
5. "আমার নাম রহিম" (offline, মনে রাখো ছাড়াই) → restart → "আমার নাম কী"
   (online)? এক উচ্চারণে দুটো fact ("আমার নাম রহিম, বয়স ২৫") বললেও?
6. "স্ক্রিনে কী আছে দেখো" → online-এ সত্যিকারের screen দেখে বলে?
   offline-এ screen-notice + reconnect-এ উত্তর?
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
