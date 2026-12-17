# SonuAI v2.7.6 — বর্তমান release status

**সর্বশেষ পর্যালোচনা:** 2026-12-16 (UTC)
**Branch:** `arena/b9dad407-sonuai` — active
**Last committed source/build commit:** `6e08ef0c0c49cbbf3016bbebb49cd85180e57598` (`fix: persist mobile audio opt-outs and improve screen quality`)
**Working-tree note:** This branch has uncommitted headless hardening, including optional Tk/PIL and PortAudio import guards, tests, and status updates. These changes are not covered by the Windows artifact built from commit `6e08ef0`.
**Verdict: headless automated Python suite on the current working tree is green; release still is not final.** Latest full pytest: **761 passed, 8 skipped** (no failures or collection errors). Seven Tk/display tests were skipped because this environment lacks Tcl/Tk/display support, and the APK binary test was skipped because no built APK is bundled. Windows installer CI smoke passed for committed source `6e08ef0` only; rebuild/retest after the current working-tree changes before treating it as the final installer. Android debug workflow failed during Android SDK setup; Android artifact/device acceptance, Windows interactive/user-machine acceptance, and release/tag remain open. The Windows installer artifact could not be downloaded into this workspace.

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
| Mobile/data/privacy/security selection: `tests/test_v258_mobile_data_voice_pc_calibration_and_ui.py`, `tests/test_privacy_consent.py`, `tests/test_release_security_gates.py` | **43 passed, 1 failed** | ঐতিহাসিক targeted run-এ এক failure `main.py` import-এর সময় sandbox-এ `tkinter` অনুপস্থিত ছিল; এখন full-suite headless guards/skip-সহ green, তবে live Tk UI আলাদা করে যাচাই হয়নি। |
| Latest full pytest (isolated provider keys, temporary test dependencies), log `/tmp/sonuai-v276-full-pytest-final-headless.log` | **761 passed, 8 skipped, 0 failed, 0 collection errors** (227.85s) | Headless Linux run. 7 Tk/display UI tests skipped (Tcl/Tk or display unavailable); 1 optional APK binary check skipped because no built APK is bundled. No APK signing/bytecode/device validation is implied. |
| Python compile + Android Java parse | Python `compileall` pass; `javalang` দিয়ে **10 Java source** parse pass | Java parser syntax check মাত্র; Gradle/APK/device/runtime build নয়। |
| Browser companion JavaScript | Rendered portal script-এ `node --check` pass | Browser/device permission/lifecycle runtime নয়। |
| `git diff --check` | clean (latest check) | Source-acceptance নয়। |

Earlier full-suite runs had collection errors and failures. The latest run is green in this headless environment, but does not validate skipped Tk/display behavior or an actual Android APK: `assets/mobile/SonuMobile-Companion.apk` is absent, so signing, compiled bytecode, install, and device behavior remain unverified. The centralized APK test is intentionally skipped until a release artifact is supplied.

## Windows EXE / Android artifact — current build result

- **Windows installer built successfully:** PR check run [50104706491](https://github.com/TitonBala/SonuAI/actions/runs/50104706491), source commit `6e08ef0c0c49cbbf3016bbebb49cd85180e57598`. All workflow steps passed: onedir build, NSIS installer/uninstaller build, silent install/uninstall smoke, PE/size verification, installed payload byte-for-byte hash check, artifact upload.
- Artifact: `SonuAI-V2.7.6-Windows-Installer`, GitHub artifact ID `17140663650`, archive size **267,489,136 bytes**, GitHub archive digest `sha256:9f8347a125eda21a3817d95b6765ab4f7a2358cd19654b4b7b49ec7de4769597`, expires **2026-12-31 16:57:21 UTC**. It contains the installer `SonuAI-Setup-2.7.6.exe`; download it from the Actions run above. The archive digest is not the inner EXE's SHA-256; the workflow did not publish a separate inner-file checksum.
- **The installer was built and CI-verified, but no local copy is attached in this workspace.** `gh run download` was attempted and failed because the artifact redirect targets an external blob-storage host blocked by this sandbox's network policy. The Actions artifact page remains the available delivery path. CI verifies a PE file and smoke-installs/uninstalls; it does not establish Authenticode signing, interactive first-launch, standard-user upgrade, AV/SmartScreen behavior, or user-machine acceptance.
- Android debug workflow [50104706219](https://github.com/TitonBala/SonuAI/actions/runs/50104706219) failed twice at **Set up Android SDK**; Gradle and compile steps were skipped. The exact setup error log could not be retrieved in this sandbox. `javalang` syntax parsing of 10 Java sources passed, but Android Gradle/APK build and device acceptance remain unverified. `assets/mobile/SonuMobile-Companion.apk` remains absent; no signed or updated Android APK is being delivered.
- PR #2 remains open; no release/tag/publication has occurred. Old artifact ID `17131205649` remains historical only and is not the current build.

## Remaining acceptance gates

1. Actions run `50104706491` থেকে `SonuAI-Setup-2.7.6.exe` নামিয়ে inner EXE-এর SHA-256 আলাদাভাবে যাচাই/রেকর্ড করুন; CI archive digest-কে EXE checksum বলবেন না। Interactive Windows first-launch/upgrade এবং user-machine acceptance এখনও আলাদা gate।
2. Android debug workflow `50104706219` Android SDK setup-এ দুবার ব্যর্থ হয়েছে; log access পুনরুদ্ধার করে SDK setup issue triage করুন, তারপর Gradle compile/debug artifact চালান। Debug build হলেও release signing/device test পৃথকভাবে দরকার।
3. Latest headless full suite **761 passed, 8 skipped, 0 failed, 0 collection errors**। 7টি skipped Tk/display UI test-কে Tk-enabled system-এ চালান; 1টি optional APK binary test release APK উপস্থিত হলে চালান। Android artifact অনুপস্থিত থাকায় APK/signing/device behavior এখনো প্রমাণিত নয়।
4. Audio OFF persistence-এর device acceptance: mic/speaker আলাদাভাবে OFF, delayed telemetry, Wi-Fi/cellular switch, socket/service reconnect, app process restart, video recording, pagehide/reload; OFF অবস্থায় hardware capture/output যেন পুনরায় না শুরু হয়।
5. PC Screen acceptance: Wi-Fi-তে text/pinch-zoom clarity, constrained cellular bitrate/data usage, voice concurrency, external high-DPI/4K display downscale এবং Android display fit/zoom পরীক্ষা করুন।
6. Release notes ও final hash-এ কেবল বাস্তবে built/verified artifacts লিখুন। PR #2 open থাকলে merge/release হয়েছে—এমন দাবি নয়।

## পূর্ববর্তী পরিবর্তন সম্পর্কে নোট

এই branch-এ আগের turns-এ safe HTTP/SSRF, mobile pairing/tunnel, logging/redaction, Android secret/backup policy, Studio deliverable validation, explicit-consent test fixture ও অন্যান্য release regression পরিবর্তন হয়েছে। তাদের source/test অবস্থা cumulative working tree-তে আছে; পুরোনো `FINAL_UPDATE_PLAN_BN.md` ও `COMPREHENSIVE_AUDIT_BN.md` কিছু অংশ audit snapshot থেকে নেয়—তাই security finding-কে বর্তমান হিসেবে উদ্ধৃত করার আগে branch source/test দিয়ে পুনরায় মিলিয়ে নিন।
