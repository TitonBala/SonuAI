# SonuAI v2.7.6 — বর্তমান release status

**সর্বশেষ পর্যালোচনা:** 2026-12-16 (UTC)
**Branch:** `arena/b9dad407-sonuai` — active
**Base HEAD:** `0845e5e3312fc8bef02fe6da7f0d4d7bf4801987` (`fix: enforce privacy controls and memory deletion`)
**Verdict: এখনো final/release-ready নয়।** Mobile audio opt-out persistence ও Live PC Screen quality-তে source/test পরিবর্তন হয়েছে, কিন্তু full suite non-green, বর্তমান source-এর Windows installer build/verification বাকি এবং Android runtime validation হয়নি। নতুন EXE এখনো তৈরি/যাচাই করা হয়নি। এই নথি আগের test/status snapshot-গুলোকে supersede করে।

## এই continuation-এ করা পরিবর্তন

### Mobile microphone/speaker OFF persistence

- Android Companion ও browser companion—দুই client-ই audio-control `audio_state_seq` বহন করে। Android service start/page reload উভয়ই fail-closed OFF epoch দিয়ে শুরু হয়; explicit local toggle-এ sequence বাড়ে।
- Desktop bridge সর্বশেষ accepted sequence রাখে এবং delayed/older sequence, সমান sequence-এর বিরোধী audio state, এবং protected state-এর পরে sequence-বিহীন legacy telemetry-কে audio control উল্টাতে দেয় না। WebSocket reconnect-এর প্রথম `hello`-তেই সমান sequence-এ local state পুনরায় ঘোষণা করা যায়; user-এর নতুন OFF epoch পুরোনো ON-কে ছাড়িয়ে যায়।
- Web companion-এর pending `getUserMedia` request generation দিয়ে বাতিল হয়; speaker OFF pending fetch abort করে ও চলমান WebAudio source থামায়। Page close/reload-এ best-effort OFF telemetry পাঠায়। Android-এ video recording আর আলাদাভাবে microphone source খোলে না—mic audio কেবল local Mic control ON থাকলেই রেকর্ড হবে। Barge-in label-ও mic auto-enable করে না।
- `tests/test_mobile_audio_opt_in.py`-তে delayed ON/OFF sequence regression এবং portal cancel/off checks যোগ হয়েছে। Remote `mic_on`/`speaker_on` command এখনো local consent ছাড়া stream চালু করতে পারে না।

### Live PC Screen clarity / data use

- Updated Android client শক্তিশালী Wi-Fi-তে 1280 px / JPEG quality 78 চায়; voice/congestion-এর সময় 960/66, অন্য mobile-data/নেটওয়ার্ক অবস্থায় 1120/72। পুরোনো client-এর জন্য server HTTP/JSON/WebSocket capture default 960/68—তাই update না-করা client-এ data use হঠাৎ বাড়ে না। Capture API width 480–1600 ও quality 45–88-এ clamp করে; cache resolution/quality profile-ভিত্তিক।
- Strong Wi-Fi-তে frame pacing ~360 ms; mobile-data/constrained অবস্থায় ~900 ms; voice-এর সময় ~820/1100 ms—voice ও data budget রক্ষার জন্য। Server HTTP binary/JSON এবং WebSocket fallback-এ requested profile প্রয়োগ করে।
- Live PC Screen UI-তে LIVE ON/OFF label ও HD-on-Wi-Fi / data-saving-on-mobile hint আছে। Android view `FIT_CENTER`-এ থাকে; উচ্চতর source resolution pinch/zoom-এ বেশি detail দেয়, কিন্তু phone-এর physical display সীমার বাইরে detail দেখাতে পারে না।

## Validation — সর্বশেষ প্রমাণ

| পরীক্ষা | ফল | সীমা |
|---|---:|---|
| Audio opt-in + Live PC Screen transport/profile + UI regression: `tests/test_mobile_audio_opt_in.py`, `tests/test_v255_fixes.py`, `tests/test_v256_weak_net_voice_screen_toggle_and_ui.py` | **14 passed** | Automated source/bridge tests; physical Android device নয়। |
| Mobile/data/privacy/security selection: `tests/test_v258_mobile_data_voice_pc_calibration_and_ui.py`, `tests/test_privacy_consent.py`, `tests/test_release_security_gates.py` | **43 passed, 1 failed** | এক failure `main.py` import-এর সময় sandbox-এ `tkinter` অনুপস্থিত; target audio/privacy tests pass। |
| Full pytest (isolated provider keys), log `/tmp/sonuai-v276-full-pytest-final3.log` | **490 passed, 47 failed, 3 skipped, 19 collection errors** (110.99s) | Green নয়। 19 collection error Tkinter-missing; failure-গুলোর মধ্যে Tk-dependent import, missing bundled APK/legacy artifacts, Linux native-audio/dependency/test-fixture issues ও unresolved historical assertions আছে। প্রতিটি failure triage ও supported Windows rerun বাকি। |
| Python compile + Android Java parse | Python `compileall` pass; `javalang` দিয়ে **10 Java source** parse pass | Java parser syntax check মাত্র; Gradle/APK/device/runtime build নয়। |
| Browser companion JavaScript | Rendered portal script-এ `node --check` pass | Browser/device permission/lifecycle runtime নয়। |
| `git diff --check` | clean (latest check) | Source-acceptance নয়। |

Earlier full-suite result `486/48/3/19`-এর তুলনায় latest run `490/47/3/19`; **suite এখনো fail/error-সহ**। Tkinter blocker, absent `assets/mobile/SonuMobile-Companion.apk`, absent historical architecture HTML, Linux PortAudio/native dependency ও test failures-কে pass হিসেবে গণ্য করা যাবে না।

## Windows EXE / Android artifact — যা এখনও নেই

- **V2.7.6 Final EXE এখনো build বা verify করা হয়নি।** বর্তমান sandbox Linux; local Windows installer build করা হয়নি।
- PR #2-এর আগের Windows Actions artifact (`SonuAI-V2.7.6-Windows-Installer`, artifact ID `17131205649`, SHA-256 `fc55013b776a8a3114911330fd383c6230cc43e146d74a3429c84ec8fc974fcf`, 267,502,894 bytes, expiry **2026-12-31 15:03:07 UTC**) হলো **শুধু পুরোনো HEAD `0845e5e…`-এর artifact**। এটি এই audio/HD পরিবর্তন অন্তর্ভুক্ত করে না এবং final EXE হিসেবে বিতরণ করা যাবে না।
- Working-tree পরিবর্তনের পর current branch-এর Windows installer workflow চালাতে হবে। Artifact-এ PE/size/SHA-256 যাচাই, CI install/uninstall smoke ও installed payload hash-check সফল না হওয়া পর্যন্ত EXE নেই বলে গণ্য করতে হবে। CI smoke interactive first-launch, standard-user upgrade, AV/SmartScreen বা user machine acceptance নয়।
- Checkout-এ `assets/mobile/SonuMobile-Companion.apk` নেই। Android code পরিবর্তনের জন্য `.github/workflows/android-companion.yml` debug validation run বা Gradle build লাগবে; debug APK release-signed APK নয়। কোনো APK বা device verification-এর দাবি করা হচ্ছে না।
- PR #2-এ পুরোনো commit-এর passing Windows checks current uncommitted source-এর check নয়। Release/tag/publication করা হয়নি।

## Remaining acceptance gates

1. Current branch source commit/push-এর পর Windows installer workflow পুনরায় চালিয়ে exact run/SHA/artifact record করুন; installer byte-for-byte install check, smoke, file type ও checksum verify করে build artifact-টি ব্যবহারকারীকে দিন।
2. সম্ভব হলে Android companion debug workflow চালিয়ে changed Java/Gradle source compile করুন; Android signing/device test আলাদা করে সম্পন্ন না হলে তার সীমা স্পষ্ট করুন।
3. 47 failed + 19 collection errors item-by-item triage করুন; Tkinter, native audio, missing APK/HTML এবং true code/test regressions পৃথক করুন। Supported Windows+Tk environment-এ full suite rerun ও skip reason (`-ra`) report করুন।
4. Audio OFF persistence-এর device acceptance: mic/speaker আলাদাভাবে OFF, delayed telemetry, Wi-Fi/cellular switch, socket/service reconnect, app process restart, video recording, pagehide/reload; OFF অবস্থায় hardware capture/output যেন পুনরায় না শুরু হয়।
5. PC Screen acceptance: Wi-Fi-তে text/pinch-zoom clarity, constrained cellular bitrate/data usage, voice concurrency, external high-DPI/4K display downscale এবং Android display fit/zoom পরীক্ষা করুন।
6. Release notes ও final hash-এ কেবল বাস্তবে built/verified artifacts লিখুন। PR #2 open থাকলে merge/release হয়েছে—এমন দাবি নয়।

## পূর্ববর্তী পরিবর্তন সম্পর্কে নোট

এই branch-এ আগের turns-এ safe HTTP/SSRF, mobile pairing/tunnel, logging/redaction, Android secret/backup policy, Studio deliverable validation, explicit-consent test fixture ও অন্যান্য release regression পরিবর্তন হয়েছে। তাদের source/test অবস্থা cumulative working tree-তে আছে; পুরোনো `FINAL_UPDATE_PLAN_BN.md` ও `COMPREHENSIVE_AUDIT_BN.md` কিছু অংশ audit snapshot থেকে নেয়—তাই security finding-কে বর্তমান হিসেবে উদ্ধৃত করার আগে branch source/test দিয়ে পুনরায় মিলিয়ে নিন।
