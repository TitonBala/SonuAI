# SonuAI Master Plan — v3.2.4 আপডেট (2026-12-16)

সম্পূর্ণ voice-operated "vibe agent"-এর জীবন্ত পরিকল্পনা। প্রতিটা release-এর
পর এই ফাইল আপডেট করা হয়। আগের প্ল্যানগুলো (v2.7.6 সিরিজ, v3.2.3) ইতিহাস
হিসেবে থাকে।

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

## 3. যাচাইকৃত সম্পূর্ণ (v3.2.4 পর্যন্ত, code + hermetic tests)
- **Tools:** 72/72 declared tool-এর handler আছে (permanent coverage test;
  v3.2.4-এ `self_check` যোগ)।
- **কান:** wake word launch-এই autostart; offline wake unmute+confirm;
  adaptive offline ear (bn/hi/en tinyASR staged); Live STT + language lock।
- **মুখ:** Live voice (mood/mode delivery) + offline piper (bn FP32 rasa /
  hi / en) ও tiny-swara (BF/BM character switch), per-sentence prosody,
  loudness normalize, pitch dead-zone।
- **চোখ:** live screen-frame loop + `screen_process`/`camera_vision`
  ("না দেখে আন্দাজ নয়" নিয়ম prompt-এ)।
- **Memory:** এক store; rolling conversation দুই পথেই record+persist
  (v3.2.2 offline immediate persist; v3.2.4 offline local fact
  extraction + reconnect backfill); queued vibe brief core memory-তে
  save/restore; online structured fact extraction; **prompt এখন merged
  memory ব্যবহার করে** (active character জেতে, shared global gaps পূরণ
  করে, profile identity শেষে — tool search-এর একই union)।
- **Project one-shot:** spoken/typed brief → matching project auto-build →
  team execution; Live-কেও একই turn-এ `project_manager(build)` ডাকতে হয়
  (prompt PROJECT RULE + spoken-vibe recovery directive)।
- **Apps:** connected_app (WA/TG/FB/Messenger/Insta window + WA/TG QR),
  send_message (বাংলা alias সহ), social_post_agent (preview → অনুমতি →
  publish), gmail, mobile_control, computer_control (click/type/keys)।
- **Safety:** loop guard, social instruction gate, confirmation tokens,
  prompt-injection taint guard — সব tool dispatch-ই এদের মধ্য দিয়ে যায়।
  `self_check` read-only diagnostics বলে Risk.LOW (কোনো confirmation লাগে না)।

## 4. v3.2.4 সংশোধন — master-plan বাকি কাজ বাস্তবায়ন
মালিকের নির্দেশে v3.2.3 plan-এর বাকি কাজগুলো স্থায়ী নিয়মের ভেতরে থেকে
সম্পন্ন করা হয়েছে (নিয়ম ভাঙে এমন ৩টি সিদ্ধান্ত ছাড়া — section 5 P2 দেখুন):

- **P2.1 হালকা পথ — offline local fact extraction:** নতুন
  `extract_facts_locally()` (memory_manager) — LLM ছাড়া, শূন্য network-এ
  bn/hi/en-এর স্পষ্ট বিবৃতি (নাম/বয়স/শহর/জন্মদিন/পেশা/প্রিয় জিনিস) user-এর
  নিজের কথোপকথন থেকেই তুলে **একই core memory**-তে `update_memory` দিয়ে
  save করে (secret sanitizer সহ)। Question ("আমার নাম কী?") বা Sonu-এর
  নিজের নাম কখনোই user fact হয় না; বাংলা/देवनागरी সংখ্যা অঙ্কে বদলে যায়।
- **P3.1 — reconnect fact backfill:** প্রতিটা offline turn
  (`notes.offline_fact_backfill`, cap ২০, restart-safe) core memory-তে
  queue হয়; Live reconnect-এর মুহূর্তেই (`_flush_vibe_queue`-এর পাশে,
  নিজস্ব thread-এ) পুরনো consent-gated provider extractor দিয়ে সেগুলোর
  richer extraction চলে। Cloud consent OFF থাকলে queue drop হয় —
  local extraction আগেই কাজ করে গেছে।
- **P3.2 — prompt-এ shared facts merge:** নতুন
  `merged_memory_for_prompt()` — Live config + Telegram context + offline
  recall তিন জায়গাতেই; active character-এর fact সবসময় জেতে, global
  shared fact gap পূরণ করে, profile identity শেষে যোগ হয়। Voice/style
  selection আগের মতোই active memory থেকেই (অন্য character-এর voice
  লিকের ঝুঁকি নেই)।
- **P2.2 আংশিক (সৎ সীমা) — offline screen প্রশ্ন:** নতুন
  `looks_like_screen_question()` (bn/hi/en) offline-এ প্রশ্নটা চিনে
  screen-specific সত্য notice দেয় ("স্ক্রিন দেখবো internet ফিরলেই") এবং
  প্রশ্নটা reconnect flush-এর জন্য queue-তেই থাকে — সেখানে Live সত্যিকারের
  screen দেখে উত্তর দেয়। Screen *বোঝা* offline-এ এখনো vision model
  ছাড়া সম্ভব নয় (local LLM নিয়ম তাই অনুমতি দেয় না)।
- **P1 সহায়ক — `self_check` tool:** এক উচ্চারণে ("সব চেক করো" /
  "সব ঠিক আছে কিনা পরীক্ষা করো") device-এ কান (bn/hi/en ear), মুখ
  (প্রতি ভাষার voice), core memory (save probe round-trip), screen
  capture (deep mode-এ আসল frame), wake word threshold আর Live
  connection একসাথে পরীক্ষা করে রিপোর্ট বলে। প্রতিটা probe আলাদা
  guarded — একটা fail হলে বাকিগুলোও রিপোর্ট হয়, exception নয়।

## 5. বাকি কাজ (Remaining)
### P1 — Device verification (মালিকের পরীক্ষা বাকি; code ঠিক আছে)
নতুন shortcut: প্রথমে **"সব চেক করো"** বলো — `self_check` রিপোর্ট দেবে
ears/mouth/memory/screen/wake/connection-এর অবস্থা। তারপর checklist
(section 6) ধরে আসল যাচাই:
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

### P2 — Design সিদ্ধান্ত (মালিকের স্পষ্ট সিদ্ধান্ত দরকার; স্থায়ী নিয়মের বাইরে)
নিচের তিনটি **ইচ্ছাকৃতভাবে বাস্তবায়ন করা হয়নি** — কারণ এগুলো মালিকেরই
স্থায়ী নিয়ম ভাঙবে (invariant 5: কোনো local LLM + 400 MiB cap)। Plan
বাস্তবায়নের নির্দেশ এই নিয়মগুলো বদলায় না; বদলাতে চাইলে স্পষ্ট করে
বললেই cap adjust করে যোগ করা হবে:
1. **Local LLM (offline semantic fact extraction + offline screen
   understanding):** সবচেয়ে ছোট usable মডেলও ~1 GB+ — installer-এর
   বর্তমান 386 MiB থেকে 3 গুণ। এখনকার হালকা পথ: rule-based extraction
   (v3.2.4) + reconnect backfill (provider) + rolling log।
2. **Browser deep automation (playwright driver ফেরত):** +~100 MB
   (মাপা 161 MB driver)। Cap 400 MiB ছাড়িয়ে যাবে। এখন system browser
   fallback + computer_control (click/type) চলে।
3. **Holistic beauty landmarks (mediapipe ফেরত):** +~63 MB (মাপা) —
   headroom মাত্র ~14 MB, cap ভাঙবে। এখন YuNet fallback চলে।
সমাধান হয়েছে: bn voice FP32-ই থাকবে (int8 harsh/buzzy শোনায় —
emotional priority)।

### P3 — Enhancement backlog (বাকি)
1. ~~Reconnect fact backfill~~ — **v3.2.4-এ সম্পন্ন**।
2. ~~Prompt shared-facts merge~~ — **v3.2.4-এ সম্পন্ন**।
3. a3 CI timeout budget পর্যবেক্ষণ (বর্তমান 300s; প্রতিটা release-এ দেখা)।
4. Per-language offline latency/quality tuning — `self_check` রিপোর্ট +
   আসল mic feedback পেলে tuned হবে (অঙ্কগুলি এক জায়গায়:
   `actions/wake_word.py` DETECT_THRESHOLD, voice_manager ear পথ)।
5. Wake-word sensitivity tuning — একইভাবে device feedback অনুযায়ী
   (বর্তমান threshold 0.6; self_check রিপোর্টে দেখা যায়)।

## 6. Device test checklist (প্রতিটা দাবি অনুযায়ী)
0. "সব চেক করো" বলো → self_check রিপোর্টে ears/mouth/memory/screen/wake/
   connection ✅? কোনটা ⚠️ হলে সেই লাইনটা জানাও।
1. কোনো vibe phrase ছাড়াই: "একটা ক্যালকুলেটর অ্যাপ বানাও" → সাথে সাথে শুরু?
2. Internet বন্ধ: একই brief → queue confirm → app restart → internet চালু →
   auto শুরু?
3. Internet বন্ধে সাধারণ chat ("একটা গান বাজাও") → সাথে সাথে উত্তর?
4. Hindi/English-এ offline কথা → শোনে ও উত্তর দেয়? (নতুন hi/en ear)
5. "আমার নাম রহিম মনে রাখো" (offline) → restart → "আমার নাম কী" (online)?
   (v3.2.4: মনে রাখো ছাড়াই বললেও — "আমার নাম রহিম" — offline-এই save হবে;
   restart-এর পরেও recall হবে।)
6. "স্ক্রিনে কী আছে দেখো" → online-এ সত্যিকারের screen দেখে বলে?
   offline-এ বললে screen-notice + reconnect-এ উত্তর আসে?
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
