# সোনুAI মাস্টার প্ল্যান — v3.2.7 (বাংলা)

**ভার্সন:** v3.2.7 (`30207`) · **ভিত্তি:** v3.2.6 (`8c9ad0b`, PR #33 merged,
artifact 405,219,514 B)
**নীতি:** হালকা সবচেয়ে আগে · কণ্ঠই পূর্ণ নিয়ন্ত্রণ · vibe-coding সবসময় ON ·
এক উক্তিতেই কাজ শেষ · bn/hi/en কান সবসময় খোলা · Hindi default · single
core memory (offline + online একই মেমরি, সব কথোপকথন তৎক্ষণাৎ সংরক্ষণ)

v3.2.6 master plan (`docs/SONUAI_MASTER_PLAN_v326_BN.md`) অনুযায়ী এবারের
রাউন্ড করা হয়েছে। Owner-এর সিদ্ধান্ত অনুযায়ী তিনটি rule-breaking আইটেম
(job rule অনুযায়ী "বাদ" দেওয়া হয়েছে): **local LLM বাদ, playwright বাদ,
mediapipe বাদ** — এগুলো আর আনা হবে না। তার বাইরে গভীর code audit-এ আরো
কয়েকটি আসল ত্রুটি পাওয়া গেছে, v3.2.7-এ সব fixed:

## v3.2.7 fixes

1. **Language-switch misfire ঠিক** (`core/live_language.py`) —
   "বাংলা গান বাজাও বলো তো" আগে bn lock-এ উল্টিয়ে দিত; কারণ bare
   "বলো" switch intent হিসেবে কাজ করত এবং বাংলা alias-ই যথেষ্ট ছিল।
   এখন bare say token (`বলো/বলুন/बोलो`) শুধু তখনই switch করে যখন
   locative ভাষা-রূপ থাকে ("হিন্দিতে বলো", "বাংলায় কথা বলো")।
   bare "ভাষা/भाषा" intent token সরিয়ে দেওয়া হয়েছে ("what is
   বাংলা ভাষা" আগে en→bn উল্টাত)। সমান position-এ সবচেয়ে লম্বা alias
   জেতে ("হিন্দিতে" > "হিন্দি")।
2. **Offline "ভুলে যাও" trailing form** (`core/voice/offline_brain.py`) —
   আগে শুধু prefix order ("ভুলে যাও X") বুঝত; স্বাভাবিক trailing
   order ("আমার নম্বরটা ভুলে যাও", "मेरा नंबर भूल जाओ") নীরবে কিছুই
   করত না — সব ভাষাতেই। এখন store-এর মতো head-form ও কাজ করে।
3. **Offline brain cross-language markers** — আগে store/forget/
   নাম/summary marker শুধু locked ভাষায় মিলত; Hindi default-এর
   নিচে বাংলায় "মনে রাখো" বললে কিছুই সংরক্ষণ হত না (single core
   memory-তে যাওয়ার আগেই হারিয়ে যেত)। এখন bn/hi/en marker সব
   মেলে, উত্তর matched ভাষায়। Summary প্রশ্ন কোনো ভাষা থেকেই
   store-এ hijack হয় না।
4. **Offline ear multi-language fallback** (`main.py`) — আগে শুধু
   locked ভাষার tinyASR model চেষ্টা করা হত; অন্য ভাষায় কথা (বা
   primary model অনুপস্থিত) হলে নীরবতা। এখন primary ব্যর্থ হলে
   বাকি bundled কানগুলো (bn/hi/en) একে একে চেষ্টা করে; শোনা text
   downstream language lock-এর কাছেই যায়, তাই নিরাপদ।
5. **self_check wake word সত্য** (`core/self_check.py`) — detector
   import থাকলেই ✅ দেখাত, কিন্তু clean install-এ trained
   `hey_sonuai` model থাকে না (user record/train করে)। এখন
   `model=present` + `runtime=available` দুটোই লাগে; model না
   থাকলে train করার নির্দেশসহ সৎ fail দেখায়।
6. **Installer dead models বাদ** (`sonu_ai.spec`) — mediapipe runtime
   v3.2.0 থেকেই excluded, তবু `holistic_landmarker.task` (13.7 MB) +
   `face_detector.tflite` installer-এ ঢুকত। এখন `_DEAD_MODELS` দিয়ে
   skip করা হয় — গ্রাহক code graceful fallback করে। Installer
   আকার ~13.9 MB কমবে।

## Owner P1 device verification (সবুজ)

সব কোড-যাচাইযোগ্য আইটেম শেষ। Windows machine-এ শেষ যাচাই:

- [ ] "সব চেক করো" / `self_check` — wake line এখন সত্যি: model না
  থাকলে train নির্দেশ আসবে, ✅ নয়
- [ ] "বাংলা গান বাজাও" — ভাষা lock না উল্টিয়ে গান চলে
- [ ] Hindi default-এ বাংলায় "মনে রাখো আমার নাম X" — offline-ও
  সংরক্ষণ হয়; reconnect-এ core memory-তে পৌঁছায়
- [ ] "আমার নম্বরটা ভুলে যাও" (trailing) — offline-ও forget হয়
- [ ] Offline-এ Hindi lock-এ bn কানে কথা — fallback ear শোনে
- [ ] Installer আকার আগের চেয়ে ~13.9 MB কম
- [ ] কণ্ঠে আবেগ/ধীরতা, character অনুযায়ী; vibe এক উক্তিতে পুরো কাজ

## P2 — owner বাদ দিয়েছেন (করব না)

- **local LLM বাদ** — offline বুদ্ধি brain-lite + core memory-তেই
- **playwright বাদ** — browser control system Chrome-এই থাকে
- **mediapipe বাদ** — gesture/face landmark runtime ও model দুটোই বাদ

## P3 backlog (device feedback অনুযায়ী)

- Device থেকে আসা আচরণ-ভিত্তিক tuning (কণ্ঠের গতি/আবেগ, ear threshold)
- bn FP32 voice রাখা হয়েছে (int8 কর্কশ — owner সিদ্ধান্ত)

## Regression pins

`tests/test_v327_plan_bugs.py` — switch misfires বনাম বৈধ switch,
forget word-order, cross-language store/forget/name, ear fallback
(primary পছন্দ + silence), self_check wake truth, spec dead-model
exclusion, এই plan doc। পুরো suite pre/post-bump 100% (0 failed) ছাড়া
version bump নয়।
