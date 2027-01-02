# সোনুAI মাস্টার প্ল্যান — v3.2.9 (বাংলা)

**ভার্সন:** v3.2.9 (`30209`) · **ভিত্তি:** v3.2.8 (`ce91a9d`, PR #35 merged,
artifact 395,097,930 B)
**নীতি:** হালকা সবচেয়ে আগে · কণ্ঠই পূর্ণ নিয়ন্ত্রণ · vibe-coding সবসময় ON ·
এক উক্তিতেই কাজ শেষ · bn/hi/en কান সবসময় খোলা · Hindi default · single
core memory (offline + online একই মেমরি, সব কথোপকথন তৎক্ষণাৎ সংরক্ষণ)

v3.2.8 plan (`docs/SONUAI_MASTER_PLAN_v328_BN.md`) অনুযায়ী বাকি P1
surface গুলো (offline brain, language detection, `self_check`) গভীরভাবে
trace করে আরো আটটি আসল ত্রুটি পাওয়া গেছে — v3.2.9-এ সব fixed:

## v3.2.9 fixes

### Offline brain (core/voice/offline_brain.py)

1. **বাংলা/হিন্দি token ভাঙন** — recall-এর `_tokens` regex
   (`[^\W_]+`) Python `re`-তে combining vowel sign (া, ি, ु…)
   ধরতে না পেরে বাংলা/হিন্দি শব্দ single-char টুকরো করে ফেলত;
   ফলে bn/hi প্রশ্নে recall প্রায় অন্ধ ছিল। এখন whitespace/
   punctuation ভিত্তিক tokenization — শব্দ গোটা থাকে।
2. **Garbled store key** — একই regex-এ `_slug` বাংলা key-কে
   `আম_র_ন_ম_র_হ_ম` বানাত। এখন পরিষ্কার `আমার_নাম_রহিম`।
3. **Recall false-positive bar** — একটা value-token hit-এই উত্তর
   আসত ("গান বাজাও" বললে শুধু গান-এর উল্লেখ থাকা note উত্তর হয়ে
   যেত)। এখন গ্রহণযোগ্য: key-hit ≥1, বা value-hit ≥2, বা
   single-token প্রশ্নে value-hit ≥1 — নাম-জিজ্ঞাসা আগের মতোই কাজ করে।
4. **Time-marker hijack** — bare "কয়টা" marker "কয়টা গান বাজাও"
   ("কয়টি গান বাজাও")-কে ঘড়ির উত্তর দিত; en bare "the time"
   substring হয়ে "the timeline"-কেও ঘড়ি বানিয়ে দিত। দুটো বদলে
   phrase-form marker ("কয়টা বাজে", "tell me the time", …)।
5. **বাংলা/হিন্দি অঙ্কের হিসাব** — "৫+৫ হিসাব করো" আগে উত্তর পেত
   না: regex `\d` বাংলা অঙ্ক নিলেও AST evaluator reject করত।
   এখন Indic অঙ্ক ASCII-তে transliterate হয়ে হিসাব হয়
   (৫×৩ → 5*3 = 15)।
6. **Cross-language intent** — store/forget v3.2.7-এ তিন ভাষাতেই
   কাজ করত, কিন্তু time/date/greeting/thanks/joke/help শুধু
   locked ভাষায় মিলত (Hindi default-এ বাংলায় "কয়টা বাজে"
   বললে নীরবতা)। এখন সব marker bn/hi/en-এ মেলে, উত্তর জিজ্ঞাসার
   ভাষায়।

### Language detection (core/live_language.py)

7. **সাধারণ English ধরা পড়ত না** — "my name is rahul" → unknown
   (stopword set-এ my/name/i/am ছিল না, hit মাত্র ১)। Pronoun/
   auxiliary যোগ করায় এখন en ধরা পড়ে; romanized bn/hi-এর
   nam/naam আলাদা token বলে ওদের detection অপরিবর্তিত।

### self_check সত্যতা (core/self_check.py)

8. Screen line `hasattr()`-এই ✅ দিত — consent OFF হলেও "ready"।
   এখন screen consent switch দেখে রিপোর্ট („consent OFF" ⚠️)।
   Default-language line unsupported ভাষা (যেমন fr profile-এ)
   হলেও ✅ দিত; এখন bn/hi/en-এর বাইরে হলে ⚠️ + Settings নির্দেশ।

## Owner P1 device verification (সবুজ)

সব কোড-যাচাইযোগ্য আইটেম শেষ। Windows machine-এ শেষ যাচাই:

- [ ] Offline-এ "কয়টা বাজে" (Hindi default-এও) — ঘড়ির উত্তর বাংলায়
- [ ] Offline-এ "৫+৫ হিসাব করো" — 10 উত্তর দেয়
- [ ] Offline-এ "গান বাজাও" — গানের note দিয়ে ভুল উত্তর নয়;
  "আমার নাম কী" — নাম বলে
- [ ] English-এ কথা বললে (lock Hindi হলেও) English-এই উত্তর
  (Latin-script English detection এখন my/name/i/am ধরে)
- [ ] "Ram Siya Ram" জাতীয় blocked গান Sonu player-এ (v3.2.8)
- [ ] PC calibration ≤30s-এ শেষ (v3.2.8); "সব চেক করো" —
  screen consent OFF হলে ⚠️ লাইন

## P2 — owner বাদ দিয়েছেন (করব না)

- **local LLM বাদ** — offline বুদ্ধি brain-lite + core memory-তেই
- **playwright বাদ** — browser control system Chrome-এই থাকে
- **mediapipe বাদ** — gesture/face landmark runtime ও model দুটোই বাদ

## P3 backlog (device feedback অনুযায়ী)

- Device থেকে আসা আচরণ-ভিত্তিক tuning (কণ্ঠের গতি/আবেগ, ear threshold)
- Innertube client versions treadmill (v3.2.8 ladder-এর log দেখে)
- Wake-word engine device tuning — trained model ছাড়া self_check
  সত্যি ⚠️ দেখায় (v3.2.7 থেকে)
- bn FP32 voice রাখা হয়েছে (int8 কর্কশ — owner সিদ্ধান্ত)

## Regression pins

`tests/test_v329_offline_brain_audit.py` — Indic token/slug,
time hijack বনাম বৈধ ঘড়ি, Indic-digit math, cross-language
brain intents, recall acceptance bar, English detection
(bn/hi romanized অক্ষত), self_check screen/language truth,
এই plan doc। পুরো suite pre/post-bump 100% (0 failed) ছাড়া
version bump নয়।
