# SonuAI v2.7.6 — বর্তমান status ও acceptance gates

**সর্বশেষ পর্যালোচনা:** 2026-12-16 (UTC)
**Branch:** `arena/b9dad407-sonuai` — active · **PR:** [#2](https://github.com/TitonBala/SonuAI/pull/2) — open
**Version source of truth:** `core/version.py` → `2.7.6`; Android `VERSION_CODE=20706`
**সর্বশেষ build/check:** প্রতিটি PR head-এর Windows ও Android status [`Actions`](https://github.com/TitonBala/SonuAI/actions?query=branch%3Aarena%2Fb9dad407-sonuai)-এ দেখুন। Artifact নেওয়ার আগে run-এর `headSha`-কে বর্তমান branch head-এর সঙ্গে মিলিয়ে নিন; পুরোনো run বর্তমান build-এর প্রমাণ নয়।

## Version audit — V2.6.1 অভিযোগ

- Desktop runtime/UI `core.version.__version__` ব্যবহার করে। Android `mobile_app/build.gradle` একই source থেকে `versionName`, `versionCode`, `BuildConfig.SONUAI_VERSION` ও `BuildConfig.SONUAI_VERSION_CODE` তৈরি করে; Android-এর নিজের version label-গুলো `BuildConfig`-নির্ভর।
- Shipped runtime/UI source-এ hard-coded `2.6.1` version পাওয়া যায়নি। তবে Android Live PC Screen-এর error hint-এ পুরোনো `v2.5.5+` লেখা ছিল; সেটি এখন compatible desktop version-এর generic hint। Status card-এ `Connected PC v…` লেখা হয় এবং ওই নম্বর **paired Windows process** থেকে আসে—এটি ফোনের companion APK-এর version নয়। পুরোনো PC process চললে এখানে `2.6.1` দেখা স্বাভাবিক; নতুন Windows installer install করে PC app restart করতে হবে।
- Studio-generated notebook-এ থাকা পুরোনো `v1.9.9` attribution-ও এখন shared version source ব্যবহার করে। UI/version regressions `tests/test_version_consistency.py`-তে যোগ হয়েছে।
- Android workflow `aapt dump badging` দিয়ে **বিল্ড করা APK**-র package name, `versionName` ও `versionCode` source-এর সঙ্গে মিলিয়ে ব্যর্থ হলে artifact upload বন্ধ করবে। Windows installer smoke test installed `DisplayVersion`-কে shared version-এর সঙ্গে মিলিয়ে দেখে।
- পুরোনো release milestone, migration key, historical test/doc-এ সংস্করণ নম্বর থাকতে পারে; সেগুলো app-এর চলতি version label নয় এবং history/migration semantics অক্ষুণ্ণ রাখতে ইচ্ছাকৃতভাবে রাখা হয়েছে।

## এই version-audit pass

- Android-এর hard-coded PC update hint সরানো, connected PC-এর version-কে companion version থেকে আলাদা করে label করা এবং generated notebook attribution dynamic করা হয়েছে।
- Windows/Android CI-তে compiled/install metadata checks যোগ হয়েছে; **বর্তমান head-এর CI পাস না হওয়া পর্যন্ত নতুন artifact-কে updated/verified বলবেন না।**
- `.Sonu_AI` vault-এ কোনো পরিবর্তন নয়; local LLM/offline TTS যোগ বা guard bypass নয়; model auto-download নয়; camera/screen/microphone/cloud-এর consent একে অপরের বিকল্প নয়।

## Validation evidence ও সীমা

- Version audit, generated-notebook label, hybrid runtime, vision, provider, mobile audio/screen ও privacy focused selection: **106 passed**। Zero Local LLM / Zero Offline TTS guard-ও এই selection-এ pass করেছে।
- `compileall` ও `git diff --check`: pass।
- পুরোনো headless full run-এর **761 passed, 8 skipped** ফল এই source revision-এর full-suite ফল নয়; full suite এখানে দাবি করা হচ্ছে না।
- ব্যবহারকারীর জন্য সংরক্ষিত 7টি Tk/display check এবং optional signed-APK binary check চালানো হয়নি; এগুলো complete বলা যাবে না।

## Release artifacts ও খোলা acceptance

- Windows workflow NSIS `SonuAI-Setup-2.7.6.exe` বানায়, silent install/uninstall smoke ও file verification চালায়। CI success interactive first launch, standard-user upgrade/data preservation, SmartScreen/AV behavior বা ব্যবহারকারীর machine-এ acceptance নয়।
- Android deliverable হলো `mobile_app`-এর SonuMobile companion—PC assistant-এর offline Android port নয়। বর্তমান automated workflow **debug-signed validation APK** দেয়; production release APK নয়। Release signing-এর জন্য Gradle-এ সমর্থিত চারটি `SONUAI_RELEASE_*` value protected build environment-এ থাকা দরকার; signing secret chat-এ দেবেন না। Real Android device-এ pairing, reconnect, audio OFF persistence ও screen-share acceptance বাকি।
- `VisionPipeline` এখনও production `main.py` capture path-এ wired নয়; existing live capture/consent owners-কে integration-এর আগে map করতে হবে। কোনো FPS/token savings, performance বা uninterrupted uptime দাবি নেই।
- Manual Windows interactive acceptance, physical Android acceptance, skipped Tk/display/APK checks, production vision integration এবং release signing/tag এখনও খোলা gate। PR #2 open; GitHub Release/tag তৈরি হয়নি।
