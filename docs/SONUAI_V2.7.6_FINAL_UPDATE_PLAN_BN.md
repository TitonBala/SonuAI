# SonuAI V2.7.6 — চূড়ান্ত আপডেট ও সমাপ্তি পরিকল্পনা

- **সর্বশেষ পর্যালোচনা:** 2026-12-16 (UTC)
- **ভাষা:** বাংলা
- **পরিকল্পনার version target:** `2.7.6` · Android version code `20706`; canonical source `core/version.py`
- **রিপোজিটরি/branch:** `TitonBala/SonuAI` · `arena/b9dad407-sonuai` (active) · base `main`
- **PR:** #2 `OPEN`; merge/release অনুমোদন হিসেবে এই নথি ব্যবহার করা যাবে না
- **Current CI/artifact truth:** exact latest branch head ও তার artifact [`Actions branch view`](https://github.com/TitonBala/SonuAI/actions?query=branch%3Aarena%2Fb9dad407-sonuai)-এ যাচাই করুন। Run `headSha` না মিললে পুরোনো EXE/APK বর্তমান build নয়।
- **Version display audit:** desktop ও SonuMobile runtime shared `2.7.6` source ব্যবহার করে; Android build output-এর manifest metadata `aapt` দিয়ে যাচাই করা হচ্ছে। `PC v…` health label connected Windows process-এর version দেখায়, ফোনের APK version নয়। পুরোনো `v2.5.5+` Live Screen hint সরানো হয়েছে। বিস্তারিত [`SONUAI_V2.7.6_STATUS.md`](SONUAI_V2.7.6_STATUS.md)-তে।
- **Release boundary:** Android CI artifact debug-signed validation APK; production-signed APK নয়। `.Sonu_AI` vault touch নয়; zero-local-model/offline-TTS policy অক্ষুণ্ণ; এই plan release approval নয়।

> **Historical snapshot notice:** নিচের বিস্তারিত audit/retest rows-এর কিছু ফল commit `6e08ef0` ও তার সময়কার working tree থেকে এসেছে। সেগুলো ইতিহাস ও scope বোঝাতে রাখা হয়েছে; current source, tests, build/artifact বা acceptance প্রমাণ হিসেবে নয়। বর্তমান validation ও খোলা gate-এর source of truth হলো [`SONUAI_V2.7.6_STATUS.md`](SONUAI_V2.7.6_STATUS.md) এবং latest exact-head Actions run।

---

## ০. পরিকল্পনার ভিত্তি ও প্রমাণের মানদণ্ড

এই পরিকল্পনা পুরোনো audit snapshot, active source ও test evidence-এর পার্থক্য বোঝাতে ব্যবহৃত। **বর্তমান branch-এর source ও পুনরুৎপাদনযোগ্য test-ই বাস্তব অবস্থা নির্ধারণ করবে**; diagram, পুরোনো audit, changelog বা class/file-এর অস্তিত্ব একা runtime প্রমাণ নয়। Release status ও শেষ validation-এর জন্য উপরের status document-ই authoritative.

### Historical re-test snapshot — source state at commit `6e08ef0` (2026-12-16)

- Arena-provided branch base commit `2d9222c05c0ff7c84daff73acedcddd2364ae15e`; source HEAD `6e08ef0c0c49cbbf3016bbebb49cd85180e57598`; cumulative working tree uncommitted। Audio epoch/off-race এবং Live PC Screen adaptive capture/profile/pacing-এর targeted tests **14 passed**।
- Latest full pytest: **761 passed, 8 skipped, 0 failed, 0 collection errors** in 227.85s (`/tmp/sonuai-v276-full-pytest-final-headless.log`), with provider-key environment variables unset and temporary dependencies on `PYTHONPATH`. 7 Tk/display-dependent tests skipped because this sandbox lacks Tcl/Tk/display; the optional APK binary test skipped because no APK is bundled. Full suite is green for the headless environment, but live desktop UI and Android binary/device acceptance remain open.
- Windows installer run `50104706491` exact source SHA `6e08ef0`-এ pass করেছে: onedir/NSIS build, silent smoke, PE/size, installed-payload hashes ও upload। Artifact download/inner EXE SHA-256 verify এবং interactive/user-machine acceptance বাকি। PR #2 open; tag/GitHub Release নেই।
- Android syntax parse pass; debug workflow `50104706219` SDK setup step-এ দুইবার ব্যর্থ হওয়ায় Gradle/APK compile হয়নি। Real-device audio OFF/reconnect ও screen-quality acceptance বাকি। **Final release gate খোলা; old artifact/source-only check-কে current build বলা যাবে না।**

এই নথিতে নিচের মানে ব্যবহার করা হয়েছে:

| চিহ্ন | মানে |
|---|---|
| **[SRC]** | সক্রিয় checkout-এর source/test/config-এ সরাসরি দেখা গেছে। এটি একা runtime acceptance নয়। |
| **[CI]** | নির্দিষ্ট CI run-এ build বা smoke test পাস করেছে। শুধু ওই run-এর পরিধির প্রমাণ। |
| **[TEST]** | নথিভুক্ত নির্দিষ্ট automated test ফল। পুরো suite বা বাস্তব ডিভাইসের বিকল্প নয়। |
| **[DOC]** | সরবরাহকৃত নথির দাবি; বর্তমান source/test না মেলালে সত্য হিসেবে ধরা হয়নি। |
| **[PARTIAL]** | প্রয়োজনীয় কিছু code path আছে, কিন্তু পূর্ণ feature contract বা end-to-end ফল প্রমাণিত নয়। |
| **[OPEN]** | সিদ্ধান্ত, Windows acceptance, Android device বা hardware/API পরীক্ষা বাকি। |

**10/10 মানে “সব diagram-এর feature তৈরি” নয়।** 10/10 মানে: scope অনুমোদিত, প্রতিটি release claim-এর source/test evidence আছে, privacy/data boundary স্পষ্ট, বাস্তব release gates পাস, এবং যা পরীক্ষা হয়নি তা পরিষ্কারভাবে “বাকি” লেখা।

---

## ১. সরবরাহকৃত ১২টি ফাইল—কীভাবে বিবেচনা করা হয়েছে

| ফাইল | এই পরিকল্পনায় ব্যবহার |
|---|---|
| `SonuAI-Architecture-Audit-Report.md` | বর্তমান source-এর সঙ্গে প্রতিটি audit allegation মিলিয়ে দেখা হয়েছে। এর header-এ ভিন্ন checkout path (`/home/user/sonu-ai-v276/`) আছে; তাই এর snapshot-কে সক্রিয় branch-এর truth ধরা হয়নি। |
| `SonuAI_V2.7.6_Update_Plan_BN.md` | baseline, permission, migration, vision, memory, test gate-সংক্রান্ত ভালো সতর্কতা রাখা হয়েছে; এর আগের source/status বর্ণনা বর্তমান branch অনুযায়ী বদলানো হয়েছে। |
| `V274_PLAN.md` | আগের build/package/upload/rollback চাহিদা ঐতিহাসিক scope হিসেবে রাখা হয়েছে; সেগুলোকে নতুন করে সম্পন্ন করার নির্দেশ ধরা হয়নি। |
| `V275_PLAN.md` | সাতটি প্রস্তাবিত Brain domain, memory, cross-platform, notification ও proactive লক্ষ্যকে proposal হিসেবে বিবেচনা করা হয়েছে—বাস্তব V2.7.6 implementation হিসেবে নয়। |
| `V275_PLAN (1).md` | `V275_PLAN.md`-এর সঙ্গে মিলিয়ে অতিরিক্ত installer, icon-path ও chat UI বিষয়গুলো regression inventory-তে রাখা হয়েছে; size estimate বা plan-কে benchmark ধরা হয়নি। |
| `V276_AUDIT_AND_PLAN.md` | Vision, C1–C9, version history, reinstall ও test-সংক্রান্ত দাবিগুলো সক্রিয় source-এ যাচাই করা হয়েছে; “সম্পূর্ণ Vision বন্ধ” দাবিটি অতিরঞ্জিত এবং brain file-সংক্রান্ত কিছু উল্লেখ সক্রিয় branch-এ নেই। |
| `V276_VERSION_CHANGELOG_AND_MISTAKE_LOG.md` | অতীতের packaging failure ও release checklist-এর শিক্ষা নেওয়া হয়েছে। এর `.Sonu_AI` vault-এ হাত না দেওয়ার নির্দেশকে এই পরিকল্পনায় কঠোর data boundary ধরা হয়েছে। Dropbox upload-এর পুরোনো record বর্তমান artifact যাচাইয়ের বিকল্প নয়। |
| `SonuAI_v2.7.2_Full_3D_Architecture (2).html` | ঐতিহাসিক feature map; code/runtime-এর প্রমাণ নয়। embedded array-তে ২৮টি node ও ৪১টি edge পাওয়া যায়। |
| `SonuAI_v2.7.4_Full_3D_Architecture.html` | আগের diagram-এর সঙ্গে structure/claims তুলনার জন্য; এটি-ও ২৮টি node ও ৪১টি edge-এর data। |
| `SonuAI_v2.7.6_Full_3D_Architecture.html` | বর্তমান লক্ষ্য-সংস্করণের claim inventory হিসেবে পড়া হয়েছে; source-এ প্রতিটি claim আলাদাভাবে যাচাই করা হয়েছে। |
| `SonuAI_v2.7.6_Full_3D_Architecture (1).html` | আগের V2.7.6 HTML-এর byte-for-byte duplicate; দুই ফাইলের SHA-256 একই (`5cdd0cf90d8b972867b6dcb65fb8c4947530fb3ce5433ead0ce1ce7f0f74d812`)। আলাদা implementation evidence নয়। |
| `সিস্টেম_আর্কিটেকচার_v1.6.1_Full_3D.html` | পুরোনো ৬-agent/dual-provider/UI/security architecture-এর ইতিহাস ও regression ধারণা হিসেবে ব্যবহার; V2.7.6 status বা ওই সময়ের “399/399” test ফলের প্রমাণ নয়। |

### Diagram-গুলোর নিজস্ব সীমাবদ্ধতা

V2.7.6 HTML-এর HUD/comment `29 nodes / 36 edges` বললেও JavaScript array-তে **২৮টি node ও ৩৯টি edge** আছে। V2.7.2/V2.7.4 HTML-তেও ২৮ node দেখা যায়। 3D layout, tour, “Verified” শব্দ বা কোনো নির্দিষ্ট token/latency সংখ্যা—কোনোটিই test report নয়। তাই node count, capability numbering, performance, “সবসময় কাজ করে” বা “0-token” দাবি release evidence হিসেবে ব্যবহার করা যাবে না।

---

## ২. সক্রিয় V2.7.6 baseline: নিশ্চিত, আংশিক ও বাকি

| ক্ষেত্র | সক্রিয় source-এ যা নিশ্চিত | অবস্থা ও বাকি কাজ |
|---|---|---|
| **Version metadata** | `core/version.py`-তে `2.7.6`; formula-তে `VERSION_CODE = 20706`। `mobile_app/build.gradle` এই source থেকে `versionName`, `versionCode` ও `BuildConfig` নেয়। `pyproject.toml`, desktop UI এবং package User-Agent-এ shared version ব্যবহারের test আছে। | **[SRC/TEST]** Audit report-এর `build.gradle = 2.6.1`, `versionCode = 276` দাবিগুলো বর্তমান branch-এ stale. Release smoke-এ desktop/Gradle/protocol metadata-র cross-check পুনরায় চালাতে হবে। `core/studio/media_apk_engine.py`-তে generated third-party Android project-এর scaffold `versionCode 1 / versionName 1.0.0`; এটি SonuAI companion-এর version নয়—পরিবর্তনের আগে আলাদা product scope যাচাই করতে হবে। `SonuAI.iss`-এও legacy script-এর version literal আছে, কিন্তু active release path নয়। |
| **Writable storage ও migration** | `core/storage/paths.py` resource root ও user-data root আলাদা করে; Windows default `%LOCALAPPDATA%\SonuAI`, সঙ্গে explicit `SONUAI_DATA_DIR` ও opt-in portable mode আছে। `core/storage/migration.py` copy-only, verify, retry ও source-retention নীতিতে legacy resource-root data নেয়। | **[SRC]** Clean Windows user install/upgrade-এ সব writable path `Program Files`-এর বাইরে আছে কি না এবং crash/interrupted migration data না হারিয়ে recover করে কি না acceptance বাকি। এই migration-কে `.Sonu_AI` vault migration বলে গণ্য করা যাবে না। |
| **Secret storage** | `core/security/keyring.py` Windows-এ DPAPI-backed secret handling ও fail-closed path দেয়; provider/key readers/writers-এর wiring এবং no-plaintext-fallback নিয়ে focused tests আছে। POSIX development mode encrypted নয়; private directory/file mode ব্যবহার হয়। | **[SRC/TEST]** Windows standard-user machine-এ legacy plaintext config, DPAPI decrypt failure, save failure, log redaction এবং update/rollback পুনরায় যাচাই করা বাকি। কোনো secret build artifact-এ ঢোকে কি না packaging gate-এ পরীক্ষা করতে হবে। |
| **Installer ও uninstaller** | Active release path `sonu_installer.nsi` + `build_installer.cmd` + Windows workflow। NSIS `MUI_ICON` এবং `MUI_UNICON`—দুটিই `assets\sonuai.ico`; `WriteUninstaller`, Start Menu uninstall shortcut ও registry `DisplayIcon` `Uninstall.exe`-কে নির্দেশ করে। Install per-user, onedir payload। `SonuAI.iss` নিজেই legacy alternative হিসেবে চিহ্নিত। | **[SRC/CI]** Windows Actions run `50104706491` exact source SHA `6e08ef0c0c49cbbf3016bbebb49cd85180e57598`-এ pass: onedir build, NSIS, silent install/uninstall smoke, installed payload file/hash verification, PE/size verification ও artifact upload। Artifact ID `17140663650`, 267,489,136 bytes, archive digest `sha256:9f8347a125eda21a3817d95b6765ab4f7a2358cd19654b4b7b49ec7de4769597`, expires 2026-12-31 16:57:21 UTC। Interactive wizard, standard-user launch/upgrade, user-data preservation, downloaded inner `.exe` checksum ও user-machine acceptance বাকি। |
| **Agent / Brain** | `agent/`-এ planner, executor, loop guard/resilience/error handling আছে; `main.py` existing session/tool lifecycle পরিচালনা করে। | **[SRC/PARTIAL]** সক্রিয় tree-তে `core/brain/` নেই; `BrainEngine`, `capability_registry.py`, `brain_upgrades.py`, `MemoryFlusher`, `MemoryCompressor`, `ContextWindow` ও `VisionEngine` নেই। `agent/`-কে নতুন Brain-এর duplicate করে তোলা যাবে না। Diagram-এর C1–C9 আগে স্থির করতে হবে। |
| **Memory** | `memory/memory_manager.py` long-term JSON, character scope, `remember`/`forget`, sanitize/prune ও `memory/lifelong_engine.py`-এর সঙ্গে SQLite facts চালায়; lifelong engine backup/GC এবং `.Sonu_AI` vault ব্যবহার করে। | **[SRC/PARTIAL]** এটি বাস্তব memory implementation, কিন্তু diagram-এর ৫-মিনিট C1 flush, ৮০-message C2 compression, ১০০-message C3 rolling buffer-এর সমান নয়। নতুন C1–C3 class আছে—এমন source evidence নেই। JSON/config data root এবং lifelong `.Sonu_AI` vault আলাদা। Vault-এ কোনো migration, merge, deletion বা update-driven modification করা যাবে না। |
| **Vision** | `main.py`-তে screen capture ও live session-এ frame-send loop আছে; `screen_visible_from_profile()` এখন missing/invalid choice-এ OFF; mobile frame, চলমান webcam service ও desktop frame-এর existing path আছে। `core/vision/camera_broker.py` camera sharing/verified capture-এ ব্যবহৃত হয়; `vision/vision_pipeline.py`-তে detector/OCR/privacy/captioner/events compose করার pipeline আছে; `actions/vision_gesture.py` camera service চালায়। | **[SRC/PARTIAL]** “Vision একেবারেই wired নয়” সঠিক নয়। তবে `core/brain`-এর C9 `VisionEngine`, `get_latest_vision()` API, brain lifecycle-এর dedicated owner নেই। Generic `VisionPipeline`-কে live brain-এর সঙ্গে সম্পূর্ণ wired বা camera-first behavior verified বলা যাবে না. Local PC app/file inventory-ও এখন স্বতন্ত্র opt-in; direct desktop screenshot/visual-targeting ও mobile PC-screen paths regression test-এ যাচাই হচ্ছে। |
| **Android ও CrossPlatformBridge** | `mobile_app/src/ai/sonu/companion/`-এ `MainActivity.java`, `SonuBridgeService.java`, `QrScannerActivity.java` ও অন্যান্য Java source আছে। `core/mobile/mobile_bridge.py`-তে start/stop, pairing/security path, versioned SonuLink capability contract ও APK metadata আছে; version source থেকে protocol metadata আসে। | **[SRC/PARTIAL]** “Java source নেই” ও “Gradle hardcoded 2.6.1” audit দাবি সক্রিয় branch-এর জন্য ভুল। `MainActivity.java`-র `ALL_29_FLAGSHIP_APPS`-এ ২৯টি entry আছে—Discord, CapCut, Spotify-সহ; ২৫-app diagram-এ এদের বাদ দেওয়ার দাবি মেলে না। `AndroidManifest.xml`-এ camera/mic/notification/foreground-service permission আছে, `allowBackup=false` এবং backup/data-extraction rule আছে। Network security config-এ LAN HTTP-র জন্য base cleartext অনুমোদিত; Android `BridgeUrlPolicy` public cleartext bridge URL block করে, কিন্তু LAN TLS migration residual। Android debug workflow `50104706219` SDK setup-এ ব্যর্থ হওয়ায় Gradle/APK compile হয়নি; real pair→voice→disconnect→reconnect device acceptance বাকি। Checkout-এ `assets/mobile/SonuMobile-Companion.apk` নেই। |
| **Mobile voice latency** | Android/desktop bridge-এ batch size connection/network state অনুযায়ী পরিবর্তিত হয়; source-এ 4800B, 9600B-সহ একাধিক size দেখা যায়। | **[SRC/PARTIAL]** Diagram-এর একটিমাত্র 60ms/80ms/4800B/`coalesce=False` contract সম্পূর্ণ source-সমর্থিত নয়। value-গুলো hardcode করে বদলাবেন না; বর্তমান adaptive path-এর PCM duration, queue, jitter, latency ও drop real device-এ মাপুন। |
| **Studio / Office / Social** | `actions/studio_action_manifest.py` হলো বর্তমান public action → alias → handler → input/output → data-flow/evidence map; `main.py` schema ও dispatcher একই source ব্যবহার করে। | **[SRC/PARTIAL]** ব্যবহারকারীর সিদ্ধান্তে V2.7.6-এর supported scope বর্তমান ৮ image + ৭ video route-এ freeze; ১৪+১৭ একটি future target, release acceptance gate নয়। `add_voiceover` আগে বর্ণিত ছিল, কিন্তু route/schema নেই। বর্তমান ৮+৭-এর success/error evidence এখনও অসম্পূর্ণ; future action নয়, এই test gap-ই Studio acceptance-এ খোলা। |

### পুরোনো audit-এর গুরুত্বপূর্ণ claim সংশোধন

| নথির দাবি | বর্তমান checkout-এ যা দেখা গেছে | সিদ্ধান্ত |
|---|---|---|
| Brain capability registry C1–C9 ভুল, কিন্তু `core/brain/capability_registry.py`-তে অন্য mapping আছে। | উল্লিখিত registry-টাই active branch-এ নেই; তিনটি নথিতে C ID-র তিনরকম/অসম্পূর্ণ mapping আছে। | Code bug বলে rename/fix শুরু নয়; **canonical capability contract user review-এ স্থির করুন**। |
| `brain_upgrades.py`-তে C1–C3 class নেই। | Active checkout-এ `core/brain/` tree-ই নেই; C1–C3 নামে class-ও নেই। | অনুপস্থিতি নিশ্চিত; কিন্তু এর মানে diagram-এর design-ই অবশ্যই বানাতে হবে—এমন নয়। |
| Mobile Java source অনুপস্থিত, app array/clock route নেই। | Java source বাস্তবে আছে; ২৯-app array-ও আছে। | Audit snapshot পুরোনো/ভিন্ন tree; বর্তমানে “source যোগ” কাজ অপ্রয়োজনীয়। Route/device behavior আলাদা করে test করুন। |
| Companion `build.gradle` 2.6.1/code 261। | Shared version source থেকে `2.7.6`/`20706` তৈরি হয়। | Stale claim; CI/source test পাস, APK-এর বাস্তব metadata এখনও আলাদা artifact দিয়ে যাচাই করতে হবে। |
| সব Vision agent থেকে disconnected। | Main session-এর screen frame loop ও mobile/webcam/desktop feed path আছে; camera ও pipeline modules-ও আছে। | “সম্পূর্ণ অচল” বলা যাবে না; আবার complete C9 engine বলাও যাবে না। Gap হলো explicit ownership/status/permission/acceptance। |
| Active installer Inno/PyInstaller launcher, NSIS নেই। | Active branch-এ `sonu_installer.nsi`; workflow NSIS build ও silent smoke চালায়। `SonuAI.iss` legacy. | বর্তমান NSIS flow-ই baseline; নতুন installer system বা duplicate NSIS বানাবেন না। |
| Hub ২৫ app; Discord/Spotify/CapCut থাকবে না। | Current app list ২৯, তিনটিই অন্তর্ভুক্ত। | Source বনাম diagram conflict—user choice দরকার; ততক্ষণ source/test list অপরিবর্তিত রাখুন। |
| Vision/Studio “0 token”, GPU encode “সব PC-তে 100%”, exact latency/action counts। | Diagram claim; current end-to-end/benchmark evidence নেই। Scene captioning/cloud, hardware ও network-ভেদে খরচ/ফল বদলাতে পারে। | কোনো marketing/performance promise নয়; measured test report ছাড়া release notes-এ লিখবেন না। |
| v2.7.6 Dropbox build/2-part archive/complete source delivery ইতিমধ্যে হয়েছে। | Attachment-এ ঐতিহাসিক delivery claim আছে; current CI installer artifact আলাদা। এই checkout-এ APK নেই। | পুরোনো Dropbox upload-কে বর্তমান installer/APK/source-এর SHA বা usability proof ধরা যাবে না। |

---

## ৩. স্থির সীমা ও আগে অনুমোদন লাগবে এমন সিদ্ধান্ত

### ৩.১ এই কাজের শক্ত সীমা

1. **`.Sonu_AI` vault-এ হাত দেবেন না।** সরবরাহকৃত changelog-এ থাকা ব্যবহারকারী-নির্দেশ অনুসারে real vault-এ migration, merge, rename, clean-up, retention/GC পরিবর্তন বা deletion নয়। এই অংশের automated test হলে কেবল isolated temporary directory/fixture ব্যবহার করতে হবে; real user path খুলে পরীক্ষা নয়। Installer/uninstaller-ও vault-টি স্পর্শ করবে না।
2. **Android deliverable scope:** বর্তমান অনুরোধ অনুযায়ী `mobile_app`-এর SonuMobile companion-ই latest source থেকে build/verify হবে; এটি PC assistant-এর offline Android port নয়। CI debug APK-কে release-signed APK বা production device acceptance বলা যাবে না। Release signing key থাকলে protected build environment-এ ব্যবহার করতে হবে; secret chat-এ নয়।
3. **Duplicate architecture implementation নয়।** `main.py`, `core/session`, `agent/`, `memory/`, `vision/`, `core/vision/` ও `core/mobile/`-এর দায়িত্ব মানচিত্র না করে নতুন `core/brain/`, দ্বিতীয় camera manager, দ্বিতীয় memory store বা দ্বিতীয় mobile bridge যোগ করবেন না।
4. **Privacy permission একে অন্যের বিকল্প নয়।** Camera permission মানেই screen capture permission নয়; screen fallback মানেই camera consent নয়। Background notification collection, wake-word, microphone, cloud caption বা proactive outreach-কে নীরবে চালু করা যাবে না।
5. **এই turn-এ কোনো Dropbox upload নয়।** ভবিষ্যতে ব্যবহারকারী স্পষ্টভাবে চাইলে তবেই distribution; পুরোনো archive/CMD অনুমান না করে বর্তমান artifact থেকে filename, byte-size, checksum ও split plan তৈরি করতে হবে।
6. নতুন heavy model/dependency যোগের আগে প্রয়োজন, Windows binary impact, license, model packaging, offline behavior ও measured resource cost দেখাতে হবে। “0 token”/“0 cost” লিখে cloud fallback আড়াল করা যাবে না।

### ৩.২ P0—implementation-এর আগে ব্যবহারকারীর সিদ্ধান্ত

| ID | সিদ্ধান্ত | নিরাপদ/কম-ঝুঁকির সুপারিশ | সিদ্ধান্ত না হলে কী আটকে থাকবে |
|---|---|---|---|
| D1 | C1–C9, v2.7.5-এর ৭ Brain component এবং “8 capability” audit-এর কোনটি canonical? V2.7.6-এ কতটুকু scope? | ID-এর বদলে semantic name ও একক owner দিয়ে ছোট contract লিখুন; “২৪/৭/never stop” ও notification/proactive scope আলাদা explicit opt-in ছাড়া defer করুন। | নতুন Brain subsystem বা C1–C9 label বাস্তবায়ন/ঘোষণা আটকে থাকবে। |
| D2 | Screen, camera, microphone/wake word, notifications, cloud vision এবং local PC inventory-এর default/consent কী? | ব্যবহারকারীর সিদ্ধান্ত: capture/collection-এর opt-in পৃথক; fresh profile-এ সব OFF; বিদ্যমান explicit saved choice অক্ষুণ্ণ। Cloud vision source-capture permission থেকে পৃথক; prompt-only text-to-image generation exception। UI status, revocation/stop এবং source gates implement করা হয়েছে। | Windows/device/hardware acceptance ও full regression বাকি; capture behavior release-ready দাবি করার আগে evidence চাই। |
| D3 | Android hub ২৫ হবে, নাকি বর্তমান ২৯ থাকবে? Discord/CapCut/Spotify-সহ/ছাড়া? | User decision না পাওয়া পর্যন্ত current source-এর ২৯-app list-কে baseline রাখুন; diagram/test/docs-কে source অনুযায়ী ঠিক করুন। | App hub-এর product decision ও APK acceptance বন্ধ থাকবে। |
| D4 | Studio-এর V2.7.6 supported action scope কী? | ব্যবহারকারীর সিদ্ধান্ত: বর্তমান ৮ image + ৭ video public route-ই V2.7.6 supported scope; `actions/studio_action_manifest.py` schema/dispatcher mapping-এর source of truth। ১৪+১৭ future target, এই release-এর gate নয়। | ৮+৭ route-এর success/error test coverage এখনও অসম্পূর্ণ; future ৬+১০ action implement/claim নয়। |
| D5 | `.Sonu_AI`-এর অবস্থান/retention? | এই পরিকল্পনায় vault পরিবর্তন নয়; শুধু current behavior অক্ষুণ্ণ রাখা ও isolated test। | Vault migration, merge, deletion বা cleanup সবই নিষিদ্ধ/অমীমাংসিত থাকবে। |
| D6 | V2.7.6 release-এর জন্য Android device, Windows edition, provider/API, GPU/CPU কোনগুলো acceptance target? | একটি reproducible Windows standard-user setup এবং একটি প্রকৃত Android device-এ Bengali voice/bridge acceptance; GPU/CPU fallback separately. | Hardware/network acceptance “OPEN” থাকবে। |
| D7 | Release signing/Dropbox distribution অনুমোদিত কি? | বর্তমান Windows CI artifact unsigned হতে পারে; signing key বাইরে রাখুন. Dropbox upload/parting user request-পরবর্তী ধাপ। | Signed release বা Dropbox delivery করা হবে না। |

---

## ৪. বাকি কাজ—প্রস্তাবিত সর্বোত্তম ক্রম ও exit gate

### ধাপ ০ — Scope freeze ও evidence ledger (**P0 · কোনো code change-এর আগে**)

- Active branch-এর baseline commit, `docs/SONUAI_V2.7.6_STATUS.md`, existing tests, CI run/artifact ও source inventory সংরক্ষণ করুন। Current PR #2 `OPEN`; full-suite/security/platform gates বন্ধ না হওয়া পর্যন্ত একে merged/released ধরে নেবেন না।
- প্রতিটি release feature-এর জন্য এক সারির ledger বানান: `claim → canonical owner/file → permission → current implementation → automated test → device/Windows evidence → status → known limit`।
- D1–D7 থেকে V2.7.6-কে কীভাবে “শেষ” বলা হবে স্থির করুন। C numbering স্থির না হলে architecture page-এ C label শুধু diagram metadata হিসেবেই থাকবে।
- **Exit gate:** agreed scope, unresolved list, baseline test command/environment এবং data boundary লিখিত; `.Sonu_AI` untouched.

### ধাপ ১ — Reproducible regression baseline (**P0**)

1. Full Python test suite dependency-সহ supported Windows environment-এ চালান; Linux-only dependency gap-কে code bug বানিয়ে test skip করবেন না। Focused tests ও full-suite ফল আলাদা রিপোর্ট করুন।
2. Prior documented result-কে সীমিত evidence হিসেবে রাখুন: focused key/storage/migration/version/provider tests **57 passed, 1 skipped**; নির্বাচিত vision tests **17 passed**। Full legacy collection missing `aiohttp`-এ আটকে ছিল; local `tkinter`-ও অনুপস্থিত ছিল—তাই full suite/desktop import validated নয়।
3. V2.7.0–V2.7.5 documents-এর historically claimed feature set থেকে regression list তৈরি করুন; শুধু source/feature name না, বাংলা input/output ও prior failure mode ধরে test করুন। v1.6.1 diagram-এর `399/399`-কে বর্তমান run হিসেবে ব্যবহার করবেন না।
4. Reproduce ছাড়া code “fix” নয়। প্রত্যেক P0 regression-এ আগে failing test/steps, পরে fix, তারপর passing regression test এবং affected surrounding tests দিন।
5. `python -m compileall -q .`, YAML/TOML parse, source/manifest version checks, `git diff --check`, secret scan ও test artifact-এর result record করুন।
- **Exit gate:** test matrix ও blocker list reproducible; pass/fail/skip-এর কারণ ও environment নথিভুক্ত; কোনো অজানা failure চেপে রাখা হয়নি।

### ধাপ ২ — Storage, secrets ও privacy boundary (**P0**)

1. Resource path বনাম writable path-এ **write-site audit** করুন (`main.py`, `ui.py`, `api_keys.py`, `providers.py`, `agent/`, `memory/`, `vision/`, `actions/`, `core/`): install directory-তে log/config/database/cache/capture লিখে কি না; `get_resource_dir()`-কে data-root হিসেবে ভুল ব্যবহার হয়েছে কি না। Static grep-কে candidate list হিসেবে নিন, runtime path test দিয়ে নিশ্চিত করুন।
2. `LOCALAPPDATA` default, `SONUAI_DATA_DIR` override ও explicit portable mode—তিনটিই isolated temp profile-এ পরীক্ষা করুন। Standard user-এর `Program Files`/read-only install থেকে app চালিয়ে PermissionError নেই; update/reinstall-এ destination data থাকে।
3. Legacy copy migration-এ missing file, corrupt JSON, destination already exists, interrupted temp write, retry ও source-retention পরীক্ষা করুন। **`.Sonu_AI`-কে migration candidate করবেন না।**
4. Windows DPAPI path: new secret save→reload, protected blob-এর decrypt failure, unavailable/unwritable file, legacy plaintext migration ও log/error redaction test করুন। Secure write ব্যর্থ হলে plaintext fallback যেন না হয়। Non-Windows dev mode encrypted—এমন দাবি নয়।
5. Android manifest/source review-এ permissions, `usesCleartextTraffic`, `allowBackup`, exported components, pairing credentials, logcat/log redaction ও OTA file path যাচাই করুন। Manifest-এর descriptive comment-কে Play Protect/Play Store certification হিসেবে লিখবেন না।
6. Fresh install, old profile ও upgrade path-এর জন্য আলাদা permission consent; UI-তে capture/source state দৃশ্যমান; disable করলে background frame/audio/cloud send এবং PC inventory scan/context বন্ধ—এই invariant পরীক্ষা করুন। Screen toggle-সহ missing/invalid choices OFF, আর saved explicit choices অক্ষুণ্ণ—এটি test করুন।
- **Exit gate:** কোনো secret plaintext leak নেই; writable path install root-এর বাইরে; migration retry-safe; privacy toggle/stop observable ও testable; real `.Sonu_AI` path স্পর্শ হয়নি।

### ধাপ ৩ — Agent/Brain ও Memory: existing owner পুনর্ব্যবহার (**P1, D1/D2-নির্ভর**)

1. `main.py`/`core/session/fsm.py`/`agent/planner.py`/`agent/executor.py`/`agent/resilience.py`-এর lifecycle, queue, cancellation, tool permissions ও shutdown map করুন। `core/brain/` নেই বলে সঙ্গে সঙ্গে আরেকটি always-on loop বানাবেন না।
2. প্রতিটি প্রয়োজনীয় কাজের একক owner স্থির করুন: session state → session FSM/main; plan/execute → agent; persistent fact memory → `memory/memory_manager.py` + `memory/lifelong_engine.py`; live screen → main/screen-feed; camera service → existing vision action/camera broker; mobile → `core/mobile/`/Android. Dashboard লাগলে `ui.py` বিদ্যমান status surface-এ যোগ হবে, নতুন parallel controller নয়।
3. D1-এ Brain capability সত্যিই অনুমোদিত হলে semantic contract লিখুন: ID/name, owner, input/output, permission, lifecycle, stale/error state, persistence, stop behavior, test. একই capability-র দ্বিতীয় state store/worker নয়।
4. Memory contract-এ user/character scope, `remember`/`forget`, backup/restore, durability ও user-visible retention স্পষ্ট করুন। `.Sonu_AI`-এর বর্তমান data বা GC/backup behavior বদলাবেন না। সব destructive/retention test fake temp vault-এ।
5. C1/C2/C3 পরে অনুমোদিত হলে—flush হবে idempotent ও scope-aware; compression token-budget/importance-aware এবং recoverable archive-সহ; context window token budget ও সাম্প্রতিক/গুরুত্বপূর্ণ turn ধরে রাখবে। Fixed 5-minute/80-message/100-message threshold-কে requirement ধরে নেওয়ার আগে user approval ও measured test চাই। Gemini provider-এর native context compression-এর সঙ্গে duplicate summary loop করবেন না।
6. `start/stop/restart`, app close, session GoAway/reconnect, cancellation, worker crash, corrupt state, offline provider ও repeated startup-এ duplicate thread/tool action হয় কি না পরীক্ষা করুন। “Never stops/never sleeps” নয়—user-এর stop/exit সর্বদা কার্যকর থাকবে।
- **Exit gate:** একক lifecycle/data owner; user stop honoured; memory scope leak নেই; repeated start/stop ও recovery test পাস; approved contract-এর বাইরে capability নেই।

### ধাপ ৪ — Vision: existing pipeline-কে নিরাপদে wire, নতুন engine নয় (**P1, D2-নির্ভর**)

1. Capture flow নথিভুক্ত/পরীক্ষা করুন: live screen (`main.py`), desktop screenshot/visual targeting (`actions/computer_control.py`, `computer_settings.py`, `code_helper.py`, `game_updater.py`), mobile/PC frames ও capture commands (`core/mobile/mobile_bridge.py`, `actions/mobile_control.py`), on-demand webcam (`actions/vision_gesture.py`, `core/vision/camera_broker.py`, `actions/screen_processor.py`), screen-feed gate, browser/UIA visual verification, এবং WhatsApp/Telegram QR preview (`connected_apps.py`)। Capture owners-এ screen/camera consent; AI provider-এ image পাঠাতে পৃথক cloud-vision consent। PC mic, wake-word, mobile mic এবং voice-identity ring buffer microphone consent মেনে চলে; revocation-এ fallback mic stream abort হয় এবং ephemeral audio/live identity clear হয়, saved voice profiles মুছে না। QR preview-ও screen opt-in চায়; OFF থাকলে browser-এ manually scan করা যায়। Browser dHash/luma screenshot capture screen-opt-in gated; `task_supervisor`-এর conditional OCR branch `vision.ocr_engine.read_screen_text` না থাকায় বর্তমানে inert, এবং screen OFF হলে dHash/OCR path fail-closed। কোন flow live cloud session-এ frame পাঠায়, কোনটি local-only, এবং local UIA metadata-কে screenshot capture থেকে কীভাবে আলাদা করা হয়েছে—তা নথিভুক্ত করুন।
2. “Vision engine” দরকার হলে আগে adapter/status contract সংজ্ঞায়িত করুন: `disabled / waiting_permission / no_frame / stale / ready / degraded / error`; latest frame-এর timestamp/source; bounded memory; worker start/stop; camera handle-এর একমাত্র owner. Adapter existing broker/pipeline reuse করবে।
3. Camera capture অনুমতি ছাড়া চালু নয়; screen capture-ও পৃথক opt-in। Camera unavailable হলে screen capture-এ স্বয়ংক্রিয় fallback-কে permission workaround করবেন না। Cloud caption/LLM-এ image পাঠানোর আগে আলাদা, স্পষ্ট consent ও cost/privacy indicator চাই।
4. VisionPipeline-এ object detection/OCR/face privacy/captioning কোন module configure হয়, model/license/resources packaged কি না, CPU/DirectML fallback ও unavailable-model state যাচাই করুন। “21 modules”, bundled model, 640×480/15fps/2-second analysis—সবই বাস্তবে inventory ও পরিমাপের পরই claim করুন।
5. Tests: capture off → zero frame send; no consent → no camera open; camera busy/black/IR/denied → clear degraded status; active shared camera → duplicate open নয়; stale frame expiry; screen multi-monitor; mobile frame/desktop fallback; session reconnect; app stop-এ camera release; cloud captions off mode; sensitive frame log/disk cleanup. Hardware result আলাদা নথিভুক্ত করুন।
- **Exit gate:** permission, frame source/time, UI status, shutdown ও network send আচরণ real Windows PC-তে প্রত্যক্ষভাবে যাচাই; untested OS/device-এ guarantee নয়।

### ধাপ ৫ — CrossPlatform/mobile bridge ও SonuMobile build/device acceptance (**P1**)

1. Source-এর SonuLink `protocol_min/max`, pairing token/authentication, request validation, device-bound state, disconnect/reset ও version negotiation-কে contract test-এ বাঁধুন; reconnect-এ পুরোনো mic/frame queue/session leak হয় কি না যাচাই করুন।
2. Android app list D3 অনুযায়ী এক জায়গায় স্থির করে source, manifest queries, UI, test ও architecture doc একসাথে align করুন। User decision না পাওয়া পর্যন্ত ২৯-app source list থেকে Discord/Spotify/CapCut বাদ দেবেন না।
3. Voice test-এ network mode/queue অনুযায়ী বর্তমান adaptive PCM batching ধরে sample duration, sample-rate conversion, jitter/underrun, interrupt/barge-in ও stop latency মাপুন; diagram-এর 4800B-কে একমাত্র valid size ধরে regression তৈরি করবেন না।
4. `build.gradle` shared source থেকে `2.7.6/20706` তৈরি করে। Latest CI companion APK-এ `aapt dump badging` দিয়ে package/version metadata match করান; debug signature-কে release signature ভাববেন না। Protected release key ছাড়া production update/signature continuity ও device install acceptance pending থাকবে।
5. Android device test: permission denial/first grant, background-service policy, battery optimization, screen lock, Wi-Fi→mobile-data switch, pairing/revoke, weak network, disconnect, reinstall/upgrade, Bengali UI/voice. Cleartext/backup behavior release policy-র সঙ্গে মিলিয়ে যাচাই করুন।
- **Exit gate:** ব্যবহারকারীর অনুমোদিত APK ও real device-এ pair→voice/frame→stop/disconnect→reconnect test; data/credential scope ও version match প্রমাণিত।

### ধাপ ৬ — Studio/action matrix ও historical regression (**P1/P2**)

1. `actions/media_studio_tools.py` ও সংশ্লিষ্ট `core/studio/`/`media_apk_engine.py`-এর public action-গুলো inventory করুন: alias, handler, required dependency/API, input, output, file overwrite rule, local/cloud, cost, failure mode, test sample। “dispatch branch আছে” মানেই successful implementation নয়।
2. D4 সিদ্ধান্তে V2.7.6 supported scope **৮ image + ৭ video**-তে freeze; ১৪ image + ১৭ video হলো future target, এই release-এর gate নয়। `actions/studio_action_manifest.py`-এ বর্তমান public canonical action, alias, handler, input/output, data-flow ও evidence map আছে; `main.py` schema এবং `media_studio_tools.py` dispatch একই map ব্যবহার করে। `add_voiceover` ঐতিহাসিকভাবে বর্ণিত হলেও schema/dispatch route নেই। Future target-এর ৬+১০ অনির্দিষ্ট action এখন implement বা supported বলে claim নয়। Release-এ যে ৮+৭ action supported বলা হবে, প্রত্যেকটির reproducible success/error sample ও permission/cost behavior লাগবে.
3. Sample-based tests: valid media, missing/corrupt input, Unicode/absolute Windows path, cloud/API offline, FFmpeg absent, GPU unavailable/CPU fallback, output path conflict, generated-vs-user image distinction, বাংলা text/shape, Office OOXML reopen, social draft/explicit publish permission, DAG retry/idempotency. Privacy boundary: prompt-only image generation is an explicit text-to-image request and is not blocked by the Cloud vision opt-in; uploading/capturing a source image remains Cloud-vision-gated, and this exception must stay visible in UI/tests.
4. Performance/capability metric device/provider-নির্দিষ্ট করে benchmark করুন। 1080p, GPU encoder, 468-point beauty, 3D LUT, 0 token/cost বা “100% কাজ করে”—প্রমাণ ছাড়া release claim নয়।
5. Image Agent v2/Video Agent v2 এবং inter-agent collaboration-কে D1/D4-তে আলাদা অনুমোদন না থাকলে V2.7.6 release blocker নয়; future scope হিসেবে আলাদা রাখুন।
- **Exit gate:** release-এ যে action support বলে ঘোষণা হবে, তার অন্তত একটি reproducible success sample, failure case ও permission/cost behavior আছে। Unsupported action success দেখায় না।

### ধাপ ৭ — Windows package/installer acceptance (**P1; source বদলালে CI পুনরায় চালাতে হবে**)

1. বর্তমান onedir→NSIS build-ই ব্যবহার করুন; `SonuAI.iss`-এ switch বা দ্বিতীয় installer যোগ নয়। Windows-এ build; Linux থেকে Windows PyInstaller cross-build দাবি নয়।
2. Current Windows Actions run `50104706491` source SHA `6e08ef0c0c49cbbf3016bbebb49cd85180e57598`-এ pass করেছে: build, NSIS, silent install/uninstall smoke, onedir/install payload file/hash verification, PE/size verification ও artifact upload। Artifact ID `17140663650`, size 267,489,136 bytes, archive digest `sha256:9f8347a125eda21a3817d95b6765ab4f7a2358cd19654b4b7b49ec7de4769597`, expiry 2026-12-31 16:57:21 UTC। [Run page](https://github.com/TitonBala/SonuAI/actions/runs/50104706491)-এ installer artifact ডাউনলোড করা যাবে। CI success interactive wizard/launch/upgrade/data-preservation acceptance নয়; archive digest inner `.exe`-এর checksum-ও নয়।
3. যেকোনো source/packaging change-এর পর Windows workflow/build পুনরায় চালান: clean onedir, `SonuAI.exe`, data/model/native DLL/Tcl-Tk/runtime files, installer PE, NSIS wizard, uninstall program, output checksum/size. Historical mistake log অনুযায়ী filename mismatch, CMD line-ending mismatch, `_tcl_data`/`_tk_data`, `numpy.libs`, missing `core/` বা ভুল build location যেন বাদ না যায়। পুরোনো archive থেকে file count কপি করবেন না—বর্তমান build মাপুন।
4. **Standard-user Windows manual gate:** fresh profile-এ install, wizard-এর custom left sidebar/header দৃশ্যমান, setup/app/Start Menu/Desktop/installed-app registry/uninstaller-এর SonuAI icon, app launch, settings/API save, upgrade/reinstall, uninstall, registry cleanup এবং external user data preservation পরীক্ষা করুন। Current custom `assets/sonuai-welcome-sidebar.bmp` 164×314 ও `assets/sonuai-installer-header.bmp` 150×57-এ Sonu AI palette, Titon Bala নাম ও সংক্ষিপ্ত description আছে; `Finish`-এর পর developer URL ও app launch হওয়া যাচাই করুন। Silent CI install ইচ্ছাকৃতভাবে link/app launch skip করে; তাই interactive UX/data preservation এখনও manual gate। Workflow onedir ও installed payload-এর file list/SHA-256 match-ও যাচাই করবে।
5. Install directory ও user data আলাদা রাখুন; uninstaller শুধু অনুমোদিত install payload সরাবে। `%LOCALAPPDATA%\SonuAI` user data এবং `.Sonu_AI` vault যেন কোনোভাবেই অপ্রত্যাশিতভাবে মুছে না যায়। Test data isolated profile-এ; real vault স্পর্শ নয়।
6. Signing key/credential Git, artifact log বা chat-এ নয়; unsigned build হলে release note-এ unsigned বলুন। SHA-256, version, byte-size ও artifact source record করুন।
7. **শুধু পরে Dropbox upload স্পষ্টভাবে চাইলে:** বর্তমান file থেকে split count হিসাব; প্রতিটি part ≤100 MB; exact filename/order/size CMD-তে মিল; `.cmd` CRLF; clean folder-এ reassembly করে byte-identical SHA যাচাই; 7-Zip SFX নয়; কোনো secret/user data নয়। পুরোনো “2 parts” বা Dropbox folder-কে অন্ধভাবে পুনর্ব্যবহার নয়।
- **Exit gate:** CI এবং manual standard-user acceptance পাস; installer/uninstaller branding ও data-preservation test pass; checksum/release metadata তৈরি; open issue release note-এ আছে।

### ধাপ ৮ — Final release review, rollback ও version record (**P0 release gate**)

- Automated test, Windows CI run, manual acceptance, Android artifact status, permissions, app/action list, build size/signature, known limits—সব ledger-এ source/run/device reference-সহ বন্ধ করুন।
- Changelog-এ **এই সংস্করণে সত্যিই করা** পরিবর্তন, test environment/result, unresolved item, artifact hash ও rollback instruction লিখুন; historical changelog-কে নতুন result হিসেবে কপি নয়।
- Rollback path হবে আগের installer/source revision-এ ফিরে যাওয়া; user data overwrite/delete নয়। Upgrade failure-এ app rollback হলেও `.Sonu_AI` untouched থাকবে।
- Dropbox/release publication শুধুমাত্র ব্যবহারকারীর অনুমোদিত deliverable/recipient অনুযায়ী; current task-এ কোনো upload নেই।
- **Exit gate:** কোনো P0 blocker/অননুমোদিত behavior নেই; test skip/failure ব্যাখ্যাত; version/source/installer metadata এক; release note ও rollback প্রস্তুত; approval ছাড়া release নয়।

---

## ৫. Release acceptance matrix

| ID | Area | Pass criteria | বর্তমান অবস্থা |
|---|---|---|---|
| A1 | Version | `core/version.py`, desktop UI/package, Gradle `versionName=2.7.6`/`versionCode=20706`, mobile bridge metadata consistent. | **[SRC/TEST]** shared source আছে; release-time re-run বাকি। |
| A2 | Full regression | Full test run dependency-complete; all failures fixed or explicitly triaged; focused tests remain green. | **[PASS / PARTIAL]** Latest headless full run: **761 passed, 8 skipped, 0 failed, 0 collection errors** (`/tmp/sonuai-v276-full-pytest-final-headless.log`). Seven Tk/display-dependent tests and the optional APK binary test were skipped for unavailable environment/artifact; run GUI tests on Tk-enabled system and APK test when a release artifact is supplied. |
| A3 | Storage | Standard-user install-root read-only; all mutable state per-user; copy migration idempotent; no data loss. | **[SRC/PARTIAL]** design/tests আছে; actual Windows upgrade acceptance বাকি। |
| A4 | `.Sonu_AI` protection | No migration, merge, deletion or update-driven modification of real vault; isolated tests only; uninstall leaves it untouched. | **[OPEN]** hard boundary; explicit real-user-data preservation test pending. |
| A5 | Secrets | Windows secret storage DPAPI/fail-closed; no plaintext fallback/log leak; build has no keys. | **[SRC/TEST]** focused tests আছে; Windows manual/package check বাকি। |
| A6 | Agent/Memory | Existing owner map; no duplicate workers/store; memory scope and user stop behave; approved capabilities tested. | **[PARTIAL/OPEN]** generic modules exist; proposed Brain C contracts unresolved. |
| A7 | Vision | Separate permissions; visible status; off means no capture/send; camera single-owner/released; stale/error states explicit. | **[PARTIAL/OPEN]** live frame code exists, dedicated engine/permission acceptance নেই। |
| A8 | Mobile | Chosen app list consistent; existing APK version/signature identified; pair/voice/disconnect/reconnect passes on target Android. | **[OPEN]** source exists; actual APK checkout-এ নেই, device acceptance not reported. |
| A9 | Studio | Canonical action manifest; declared supported actions have success/error tests; cloud/GPU/fallback truthful. | **[PARTIAL/OPEN]** V2.7.6 scope is frozen at the current 8 image + 7 video routes and the schema/dispatch manifest is aligned. Direct success/error test coverage is still incomplete; the 14 + 17 count is a future target, not a V2.7.6 blocker. |
| A10 | Installer | NSIS per-user onedir; setup/uninstall icon and uninstall program; clean install/uninstall; manual wizard/upgrade/data retention. | **[CI/PARTIAL]** Run `50104706491` on exact SHA `6e08ef0c0c49cbbf3016bbebb49cd85180e57598` passed build, silent smoke, payload hash checks and upload. Artifact ID `17140663650`; manual wizard/launch/upgrade/data-preservation and independent `.exe` verification remain open. |
| A11 | Security/privacy | Android permission/backup/cleartext review; separate consent controls; redacted logs; no unapproved notification/proactive capture. | **[OPEN]** manifest/source needs policy review and device validation. |
| A12 | Release | Checksums, changelog, rollback, known issues, authorization for artifact upload; no untested claim. | **[OPEN]** PR #2 is open; no v2.7.6 Git tag or GitHub Release exists. This document is not release approval. |

---

## ৬. Release/rollback checklist

### Release-এর আগে

- [ ] D1–D7 সিদ্ধান্ত এবং feature scope লিখিতভাবে close/approve।
- [ ] `.Sonu_AI` real vault touched নয়; tests isolated temporary data-তে।
- [ ] Full Python suite ও targeted tests environment/result-সহ record; unsupported platform/device স্পষ্ট।
- [ ] Source/version/manifest consistency test; Android version code `20706`; generated app scaffold-কে companion version ভেবে bump নয়।
- [ ] Vision/mobile permission state, “off means no capture/send” এবং stop/disconnect invariants verified।
- [ ] Studio supported-action manifest ও প্রত্যেক advertised action-এর sample/error evidence।
- [ ] Windows Actions build/smoke passed; standard-user install, launch, upgrade, uninstall ও user-data preservation manual acceptance passed।
- [ ] Setup/uninstaller branded; Finish-এ developer URL ও app auto-launch; onedir/install file-hash parity, actual artifact SHA-256/size/signature/version logged; unsigned হলে ঘোষণা।
- [ ] Changelog, known limitations, installation/upgrade/rollback instructions সম্পূর্ণ।
- [ ] কোনো Dropbox/APK/third-party upload কেবল user authorization-এর পর; split/reassembly/name/CRLF যাচাই করা।

### Rollback trigger

- Permission/privacy toggle উপেক্ষা করে capture/send;
- secret plaintext/log leak, user data loss, `.Sonu_AI`-এ accidental change;
- Windows standard-user install/launch/uninstall failure;
- Android pairing/voice disconnectে stuck microphone/audio/frame;
- source/installer/APK version mismatch;
- supported action false success বা output corruption।

Rollback-এ app/installer version-এ ফিরে যাবেন, **user data delete/overwrite নয়**; incident ও recovery evidence changelog-এ নথিভুক্ত হবে।

---

## ৭. 10/10 review-এর “Definition of Done”

V2.7.6-কে final/release-ready বলা যাবে কেবল তখনই, যখন:

1. সব ১২টি supplied document-এর claims reconcile হয়েছে; stale audit/diagram থেকে কোনো unverified bug বা feature সরাসরি code-এ নেওয়া হয়নি।
2. প্রতিটি shipped feature-এর canonical owner, permission, test ও evidence ledger-এ আছে; C1–C9 ambiguity আর hidden assumption নয়।
3. Active source/version metadata ঠিক; Java source বা version-number ভুল বোঝা থেকে duplicate work হয়নি।
4. `.Sonu_AI` vault অক্ষত; requested SonuMobile build latest source/version metadata-র সঙ্গে মেলে; release signing/device acceptance আলাদা gate; unrequested Dropbox upload নেই।
5. Full suite এবং feature-specific regression tests পাস/triage; skipped/unavailable hardware tests স্পষ্ট।
6. Screen/camera/microphone/notification/cloud data flow consent-gated ও user-visible; stop সত্যিই stop করে।
7. Memory ownership/scope, crash/reconnect, migration ও rollback data-loss test পাস—real vault touch না করে।
8. Mobile protocol, Android permission, app count, voice behavior ও existing APK metadata target device-এ যাচাই।
9. Studio action count/behavior source/test-এ canonical; performance claims measured. Unsupported behavior false-success নয়।
10. Windows onedir NSIS build CI এবং manual standard-user acceptance পাস; installer ও uninstaller-এর SonuAI icon এবং working uninstall path প্রমাণিত; user-data preservation নিশ্চিত।
11. Versioned changelog, artifact checksum, release notes, known limitations ও rollback নির্দেশনা তৈরি।
12. Open decisions/risks release-scope-কে প্রভাবিত করলে user approval ছাড়া release ঘোষণা নয়।

---

## চূড়ান্ত সুপারিশ

V2.7.6-কে **নতুন “Always-On Brain” architecture শূন্য থেকে বানানোর কাজ নয়**, বরং বর্তমান branch-এর version/storage/DPAPI/NSIS baseline-কে সত্যনিষ্ঠভাবে যাচাই, বিদ্যমান agent–memory–vision–mobile owner map করা, permission ও data policy স্থির করা, তারপর বাস্তব hardware/Windows acceptance দিয়ে release বন্ধ করার কাজ হিসেবে ধরাই সবচেয়ে নিরাপদ ও কম-duplicate পথ।

সবচেয়ে জরুরি বাকি gate: **(১) C1–C9 ও always-on scope অনুমোদন, (২) capture/privacy defaults, (৩) ২৫ বনাম ২৯ Android app list, (৪) ১২/১৪/১৭ Studio inventory, (৫) Tk-enabled desktop UI ও Windows interactive install/upgrade/data-preservation acceptance, (৬) Android APK/device validation**। Headless full pytest green (**761 passed, 8 skipped**); skipped GUI/APK coverage-কে platform acceptance হিসেবে গণ্য করবেন না।

NSIS uninstall program ও setup/uninstaller brand icon-এর source/CI baseline ইতিমধ্যে আছে; সেটি নতুন করে লেখার প্রয়োজন নেই। কোনো app/source change হলে Windows ও Android CI latest head-এ পুনরায় চালাতে হবে। অনুরোধকৃত SonuMobile companion build করা যাবে; release key/device acceptance ছাড়া production-signed APK দাবি নয়। `.Sonu_AI` vault স্পর্শ করা হবে না, এবং এই পরিকল্পনা একা release বা Dropbox publication-এর অনুমতি নয়।


## ৮. পরবর্তী feature release — V2.7.6 থেকে আলাদা

নতুন user-facing feature release-এর জন্য SemVer অনুযায়ী প্রস্তাবিত target **SonuAI v2.8.0** (`VERSION_CODE=20800`); এটি proposal, বর্তমান version bump নয়। প্রথমে v2.7.6-এর P1/privacy/full-suite/platform gates বন্ধ ও release করতে হবে। তারপর [`SONUAI_V2.8.0_ROADMAP_BN.md`](SONUAI_V2.8.0_ROADMAP_BN.md)-এ প্রস্তাবিত Privacy & Memory Center, Studio Job Hub এবং secure SonuLink Connection & Permission Monitor-এর contract/acceptance approve করে implementation শুরু করা যাবে। এই roadmap কোনো P1 fix, v2.7.6 APK/installer acceptance বা release approval-এর বিকল্প নয়।
