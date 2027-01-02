# সোনুAI মাস্টার প্ল্যান — v3.2.8 (বাংলা)

**ভার্সন:** v3.2.8 (`30208`) · **ভিত্তি:** v3.2.7 (`7fb920b`, PR #34 merged,
artifact 395,061,566 B)
**নীতি:** হালকা সবচেয়ে আগে · কণ্ঠই পূর্ণ নিয়ন্ত্রণ · vibe-coding সবসময় ON ·
এক উক্তিতেই কাজ শেষ · bn/hi/en কান সবসময় খোলা · Hindi default · single
core memory (offline + online একই মেমরি, সব কথোপকথন তৎক্ষণাৎ সংরক্ষণ)

v3.2.7 plan (`docs/SONUAI_MASTER_PLAN_v327_BN.md`) অনুযায়ী বাকি কাজ শেষ —
কিন্তু owner device-এ দুটো বাস্তব সমস্যা আবার ধরা পড়েছে (screenshot +
log, 2027-01-02): **ইউটিউব প্লেয়ারে ভিডিও প্লে হয় না** ("This video blocks
playback inside apps") এবং **PC calibration সম্পন্ন হয় না**। দুটোরই
কোড-স্তরের মূল কারণ খুঁজে v3.2.8-এ fixed:

## v3.2.8 fixes

### YouTube player (আসল কারণ + সমাধান)

1. **Innertube client ladder** (`actions/youtube_video.py`) — stream
   extraction একটাই ANDROID 19.09.37 (2024) context ব্যবহার করত; 2026-এ
   YouTube ওই stale client reject করে (LOGIN_REQUIRED / streamingData
   নেই), আর device-এ yt-dlpও bundled নয় — তাই embedding-blocked প্রতিটা
   ভিডিওতেই direct stream ব্যর্থ হয়ে blocked overlay আসত। এখন JS-less
   ladder: **VISIONOS → ANDROID_VR → ANDROID 21.26.364 → IOS** (yt-dlp
   2026.12-এর current params mirror করা; yt-dlp নিজেও JS runtime না
   থাকলে visionos-কেই default fallback হিসেবে ব্যবহার করে)। প্রথম
   client যা playability OK + direct URL দেয়, সেটাই জেতে; ব্যর্থতা
   log-এ একবার করে লেখে (আগে নীরবে মারা যেত)।
2. **Search ladder** — innertube search-ও একই stale client ব্যবহার করত;
   এখন ANDROID → ANDROID_VR → VISIONOS ladder, প্রথম non-empty উত্তর।
3. **`_resolve_search` innertube fallback** — HTML results page bot-wall
   হলে আগে "পাইনি" ফিরত; এখন `_search_candidates` (HTML + innertube)
   fallback দিয়ে ভিডিও খোঁজে।
4. **Player JS fresh retry** — embed-block হলে stream extraction একবার
   ব্যর্থ হলেই upload hunt-এ যেত; এখন একবার fresh re-extract চেষ্টা
   করে (transient hiccup-এ track মরে না)।
5. HEADERS Chrome UA 130 → 141।

প্রবাহ এখন: embeddable → iframe · embed-blocked → direct stream
(visionos/vr/android/ios ladder) · stream ব্যর্থ → alternative upload ·
সব ব্যর্থ → blocked overlay (শেষ পথ)।

### PC calibration (আসল কারণ + সমাধান)

6. **Scanner hard deadlines** — registry loop-এর প্রতিটা entry-তে
   InstallLocation/DisplayIcon stat/probe চলত, UNC/network path হলে
   একেকটা 30s+ block করতে পারে; কোনো overall deadline ছিল না — বড়/
   network PC-তে scan মিনিট ধরে চলত, animated window finish state-এ
   পৌঁছাত না, flow latch বসত না, প্রতিটা launch-এ একই অসম্পূর্ণ
   calibration আবার offer করত। এখন `run_full_pc_calibration(budget_s=30)`
   প্রতিটা scanner-কে deadline দেয় (apps ~18s, files ~27s), deadline
   পার হলে partial result-সহ শেষ হয়ে snapshot **সবসময় save** হয়।
   Remote (UNC) path probe পুরোপুরি skip। Stage timing log-এ যায়।
7. **Tool bounded wait** — voice টুল 60s executor timeout-এর ভেতর
   scan শেষ করতে না পারলে timeout + কিছুই save নয়। এখন 20s bounded
   wait; শেষ না হলে "background-এ scanning" উত্তর, daemon শেষ করে
   snapshot save করে + log দেয়।
8. **UI watchdog (45s)** — worker stall করলেও window DONE বাটনসহ মুক্তি
   দেয়; scan background-এ চলতে থাকে। Destroyed window-এ `_finish`
   guard।

## Owner P1 device verification (সবুজ)

সব কোড-যাচাইযোগ্য আইটেম শেষ। Windows machine-এ শেষ যাচাই:

- [ ] "Ram Siya Ram" জাতীয় label-blocked গান — এখন Sonu-র নিজের
  player-এই বাজবে (blocked screen নয়); log-এ `[YouTube] stream
  extraction failed` লাইন এলে কোন client কী বলল দেখা যাবে
- [ ] "বাংলা গানটা বাজাও" — search bot-wall হলেও innertube-এ পায়
- [ ] "PC calibration করো" / প্রথম launch — calibration ≤ ~30s-এ শেষ,
  window আটকে থাকে না; শেষ হলে flow latch বসে, আর offer আসে না
- [ ] "সব চেক করো" / `self_check` — wake line সত্যি (v3.2.7)
- [ ] কণ্ঠে আবেগ/ধীরতা, character অনুযায়ী; vibe এক উক্তিতে পুরো কাজ
- [ ] Installer আকার v3.2.7-এর ~395 MB-এর আশেপাশে (কোনো বড়
  dependency যোগ হয়নি — innertube ladder শুধু HTTP request)

## P2 — owner বাদ দিয়েছেন (করব না)

- **local LLM বাদ** — offline বুদ্ধি brain-lite + core memory-তেই
- **playwright বাদ** — browser control system Chrome-এই থাকে
- **mediapipe বাদ** — gesture/face landmark runtime ও model দুটোই বাদ

## P3 backlog (device feedback অনুযায়ী)

- Device থেকে আসা আচরণ-ভিত্তিক tuning (কণ্ঠের গতি/আবেগ, ear threshold)
- Innertube client versions treadmill: YouTube client retire করলে
  ladder-এর কোনো একটা ধাপ আপডেট লাগতে পারে — log line-গুলো সেটা
  ধরিয়ে দেবে
- bn FP32 voice রাখা হয়েছে (int8 কর্কশ — owner সিদ্ধান্ত)

## Regression pins

`tests/test_v328_youtube_calibration.py` — innertube ladder
(blocked/ciphered/all-fail), search ladder, resolve fallback, JS fresh
retry pin, calibration deadlines (plumbing + past-deadline + remote
guard + windows-source pins), tool background/fast/error paths, UI
watchdog pin, এই plan doc। পুরো suite pre/post-bump 100% (0 failed)
ছাড়া version bump নয়।
