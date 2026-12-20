# SonuAI v2.7.6 — সমন্বিত Architecture ও Phased Implementation Plan

**তারিখ:** 2026-12-16 UTC

**লক্ষ্য:** memory/vision নির্ভরযোগ্য করা, project agent-কে user-এর topic/brief-এ আটকে রাখা, এবং Wi‑Fi/LAN ছাড়াই mobile-data pairing চালু করা—কোনোটিকেই শুধু test pass বা source change দিয়ে “সম্পন্ন” না বলা।

**Version guard:** visible version `2.7.6`; canonical Android `VERSION_CODE=20706` অপরিবর্তিত থাকবে। Dropbox-এর `276`-কে একই release ধরে নেওয়া যাবে না।

## 1. Executive summary

তিনটি দেওয়া architecture-কে আলাদা নতুন agent stack হিসেবে বসানো উচিত নয়। বর্তমান repo-তে ইতিমধ্যে project-domain router, image/video/office engines, multi-stage code-project workflow, worker isolation এবং deliverable validation আছে। সেরা পথ হলো সেগুলোকে একটি **immutable Task Contract + deterministic routing + sandboxed execution + contract-aware acceptance gate**-এর অধীনে একীভূত করা, তারপর শুধু বাস্তব capability gap—বিশেষ করে PDF writer, provider capability routing ও vision production integration—যোগ করা। পুরোনো action/API-গুলো compatibility facade হিসেবে রাখতে হবে; হঠাৎ delete/rename নয়।

Mobile-data path-এর একটি **source-verified configuration blocker** পাওয়া গেছে: নতুন install-এ Anywhere Internet Mode ও user opt-in দুটোই `False`; bridge কেবল দুটো explicit opt-in সত্য হলেই Cloudflare tunnel চালায়; বর্তমান production source-এ `set_anywhere_internet_mode()`-এর কোনো UI caller পাওয়া যায়নি। ফলে app card-এ “Wi‑Fi or 4G/5G” লেখা থাকলেও fresh install থেকে remote tunnel চালু করার user control ছিল না। আমি Settings → Apps → Sonu Mobile Connect-এ explicit, confirmation-সহ enable/disable control যোগ করেছি এবং HTTPS tunnel প্রস্তুত না থাকলে remote mode-এর QR-কে LAN URL-এ নীরবে fallback করা বন্ধ করেছি।

দেওয়া দুই runtime log-এ event message-এর জায়গায় কেবল `[details omitted for privacy]` আছে; তাই ওই নির্দিষ্ট warning-এর DNS, tunnel, relay, firewall, pairing বা Android route—কোনোটির কারণ log থেকে প্রমাণ করা যায় না। Code-verified blocker fix করা হয়েছে, কিন্তু physical Android/mobile-data acceptance এখনও করা হয়নি।

## 2. Source crosswalk — আগে যা আছে, কীভাবে reuse হবে

| প্রস্তাবিত অংশ | বর্তমান source path/ক্ষমতা | বাস্তবায়নের সিদ্ধান্ত |
|---|---|---|
| Deep Thinker ও domain router | `core/studio/domain_agents.py`, `core/studio/chief_researcher.py` | নতুন router না বানিয়ে একই classifier/clarification gate-এ immutable brief ও deliverable contract যোগ করতে হবে। বর্তমান routing keyword-ভিত্তিক; test corpus ও final scope validation দরকার। |
| Image/video specialist | `core/studio/media_apk_engine.py`, `actions/media_studio_tools.py`, `core/studio/animation_engine.py`, `core/studio/asset_bridge.py` | `actions/media/`-এর প্রস্তাবিত sub-agent ধারণা capability boundary হিসেবে নিন, কিন্তু একই কাজের দ্বিতীয় engine/manager নয়। প্রথমে public action contract স্থির রেখে module-ভিত্তিক refactor করুন। |
| GPU/local-first + generation API | `core/device/gpu_compute.py`, `core/studio/project_api_hub.py`, `core/studio/media_apk_engine.py` | capability registry দিয়ে local edit বনাম generative model আলাদা করুন। “Gemini Vision” image/video generation provider নয়—provider-এর প্রকৃত modality/capability যাচাই না করে route করা যাবে না। CPU fallback-কে GPU acceleration বা বিষয়বস্তুর সঠিকতার প্রমাণ বলা যাবে না। |
| Office agents | `actions/office_builder.py` (direct PPTX/XLSX); `core/studio/media_apk_engine.py::run_office_and_draft_bundler` (project DOCX/XLSX/PPTX); `actions/pdf_reader.py` (read) | `office_builder.py` delete নয়—existing call sites-এর জন্য facade রাখুন। Office task router-কে দুই entry point একীভূত করতে দিন; PDF creation আলাদা gap হিসেবে যোগ করে DOCX/PDF বাংলা font ও render test করুন। |
| Coding Engineer team | `projects.py` (project lifecycle ও Planner/Coder/Builder/Reviewer/Fixer stages), `core/studio/chief_researcher.py`, `core/security/sandbox.py`, `core/studio/token_optimizer.py` | নতুন `agent/coding/` pipeline duplicate না করে বর্তমান project lifecycle-এ coding-specific context, sandbox policy, retry limit ও acceptance evidence যুক্ত করুন। Arbitrary `subprocess`, dependency install বা optimize-write স্বয়ংক্রিয়ভাবে চালানো যাবে না। |
| Shared task result/worker | `core/studio/agent_protocol.py`, `core/studio/worker_pool.py` | existing isolation ও non-empty-file validation রাখুন; validator-এ domain/path/contract তথ্য শেষ পর্যন্ত propagate করা দরকার। বর্তমানে validator `expected_domain` সমর্থন করলেও worker result তৈরির call path-এ তা ধারাবাহিকভাবে pass হচ্ছে না—এটি পরের fidelity phase-এর নির্দিষ্ট কাজ। |
| Lifelong memory | `memory/memory_manager.py`, `memory/lifelong_engine.py`, `main.py` | বর্তমানে JSON mirror ও SQLite lifelong DB—দুটোতেই write path আছে; canonical/consistency policy, backup, recall/delete ও cloud-memory consent service lifecycle-এ স্থিতিশীল করুন। “24/7 available” মানে নিজে থেকে 24/7 screen/camera capture নয়। |
| Vision | `core/privacy/consent.py`, `core/mobile/mobile_bridge.py`, Android `MainActivity.java`/`SonuBridgeService.java`, `vision/` | source/consent owner-গুলো আলাদা রাখুন। `docs/SONUAI_V2.7.6_STATUS.md`-এ বর্তমান `VisionPipeline` production `main.py` capture path-এ wired নয় বলা আছে; mobile live capture থাকাকে desktop vision completion ধরে নেওয়া যাবে না। |

### প্রস্তাবিত end-to-end architecture

```text
User request + approved references
        │
        ▼
Intake / clarification ── immutable Task Contract (brief, topic, scope, formats, constraints, consent)
        │
        ▼
Deterministic domain dispatcher (code | image | video | office | social-draft | vision)
        │
        ├── Domain-specific orchestrator + task-scoped context
        ├── Local capability adapter (CPU/GPU/FFmpeg/Office libraries)
        └── Explicit external provider adapter (only real supported model capability)
        │
        ▼
Sandboxed worker / bounded retries / sanitized diagnostics
        │
        ▼
Acceptance gates: path + extension + non-empty + domain + topic/scope + requested quality/tests
        │
        ▼
Manifest with verified files and failed checks; only then may the UI say READY

Separate runtime: persistent local memory store/service; cloud memory is separately opted-in.
Vision sources: individually consented and demand-driven; never enabled by memory uptime.
Mobile remote path: opt-in HTTPS tunnel + encrypted rendezvous + signed remote requests;
LAN is only the local fast path, not a prerequisite when the HTTPS route is READY.
```

## 3. Topic/brief fidelity — non-negotiable contract

প্রতিটি task শুরু হওয়ার আগে `project_manager` একটি task-scoped contract তৈরি করবে, যেমন:

```json
{
  "brief_verbatim": "user-এর আসল brief; কোনো summarizer এটি overwrite করবে না",
  "topic_anchor": "brief থেকে নির্ধারিত মূল বিষয়",
  "domain": "video",
  "required_deliverables": ["mp4"],
  "constraints": ["9:16", "Bangla narration"],
  "explicit_handoffs": [],
  "consent": {"reference_image_cloud_analysis": false},
  "acceptance_checks": ["topic উপস্থিত", "aspect ratio মেলে", "শুধু চাওয়া deliverable"]
}
```

### Execution rules

1. **Brief source of truth:** verbatim brief + সর্বশেষ user correction প্রতিটি agent-এ structured field হিসেবে যাবে; generated plan কখনো user instruction-এর চেয়ে উচ্চ priority পাবে না।
2. **No scope invention:** logo, website, social copy/post, extra image/video, report, dependency install বা package কেবল contract-এ থাকলে তৈরি হবে। Existing asset bridge-ও একই শর্ত মানবে। Publish/send সবসময় পৃথক explicit approval চায়।
3. **Clarification before guessing:** topic, target format, source/reference intent বা video ratio অস্পষ্ট হলে `chief_researcher`-এর clarification gate থামাবে; generic default দিয়ে deliverable বানিয়ে success দেখাবে না।
4. **Format routing:** `report` মানেই DOCX+PDF নয়; user যে exact format বলেছে সেটাই বানাতে হবে। Invoice/PDF ইত্যাদি keyword থেকে format অনুমান করলে contract-এ তা স্পষ্ট দেখিয়ে confirm/override করা যাবে।
5. **Acceptance is stronger than extension:** `agent_protocol.validate_deliverables`-এর path-containment, symlink rejection, file-size ও domain-extension checks বজায় রাখুন; পাশাপাশি `expected_domain` এবং contract ID worker-এ propagate করুন। তারপর topic/brief checklist, format/ratio, input-reference semantics, code build/tests যোগ করুন। কেবল `.mp4` বা `.png` আছে মানেই তা সঠিক বিষয়ের কাজ নয়।
6. **Fail honestly:** topic mismatch, forbidden extra asset, no verified file, unavailable model/provider বা test/build failure হলে READY নয়; UI-তে failed check ও next action দেখাবে। Reviewer/fixer retries সীমিত, একই ক্ষতি/ভুল output বারবার overwrite নয়।

### Topic-fidelity acceptance corpus

প্রতিটি domain-এর positive/negative/mixed request regression tests-এ থাকবে। উদাহরণ:

- “Satkhira-র নদীভাঙন নিয়ে 9:16 explainer video” → river erosion, Satkhira context ও 9:16 MP4; random rose image, website বা social post নয়।
- “একটি bakery-র logo তৈরি করো” → logo image/vector requested bundle-ই; full website/project নয়।
- “আমার fisheries shop-এর জন্য website বানাও” → code project; user না চাইলে standalone poster/video/report নয়।
- “এই portrait থেকে background remove করো, মুখ/বিষয় অপরিবর্তিত রাখো” → একই subject-এর edited image; নতুন portrait নয়।
- “sales নিয়ে Word report এবং Excel workbook বানাও” → কেবল DOCX+XLSX; PDF/PPTX অনুরোধ না থাকলে নয়।
- “আগের brief বদলে এখন শুধু logo করো” → নতুন task পুরোনো project-এর domain/ratio/style/asset-গুলোকে অকারণে inherit করবে না।

প্রতি test-এ exact artifact list, extension, brief topic keyword/evidence, excluded modality, output size/format এবং expected failure/clarification assert করতে হবে। Prompt-এ “topic মেনে চল” লেখা একা acceptance নয়।

## 4. Memory 24/7 এবং vision — আলাদা service ও consent

### Memory availability

- বর্তমান `memory_manager.py` JSON mirror ও SQLite lifelong DB—দুটোই update করে; একটিতে write সফল হলেই save success হতে পারে। তাই 24/7 phase-এর প্রথম কাজ হবে canonical store/repair policy নির্ধারণ, mirror divergence শনাক্ত/repair, SQLite/JSON read order স্থির করা, এবং UI/voice loop বন্ধ হলেও memory data টিকে থাকা। Lightweight service lifecycle—OS startup, heartbeat, crash restart, graceful shutdown—নির্ধারণ করুন; full desktop UI বা voice capture loop-কে memory daemon হিসেবে জোর করে চালাবেন না।
- Idempotent event/queue ingestion, bounded retry, schema migration, DB integrity check, encrypted/ACL-protected local storage, rotation/retention ও verified backup/restore যোগ করুন। Backup status, last successful write/recall, service uptime ও failure reason privacy-safeভাবে দেখান।
- Manual save/forget/delete-কে automatic conversation extraction থেকে আলাদা রাখুন। Automatic memory collection, mobile observation, cloud extraction/embeddings—প্রতিটি consent gate অক্ষুণ্ণ; `cloud_memory` OFF থাকলে personal facts provider prompt-এ যাবে না।
- Service test: app restart ও OS reboot-এর পর fact recall; duplicate event না হওয়া; network/API unavailable-এ local save/recall; corruption/backup restore; forget/clear-এর পর JSON, active DB/index ও backup policy-তে সঙ্গত deletion; cloud-memory OFF/ON redaction boundary।

### Vision

- “memory service সবসময় চালু” কখনো screen/camera/microphone capture-এর অনুমতি নয়। `memory`, `screen`, `camera`, `cloud_vision` পৃথক থাকতে হবে। Default-এ continuous capture OFF; user-এর দৃশ্যমান action বা অনুমোদিত session ছাড়া frame সংগ্রহ/পাঠানো হবে না।
- Phase 1-এ source map: PC screenshot/window capture, Android MediaProjection screen, front/back camera, file/reference image—প্রতিটির permission, local cache, provider transfer, retention ও stop path লিখিত ও tested।
- Production integration-এর পর frame freshness, stale-frame timeout, resolution/data pacing, pause/revoke immediacy, screen-consent denial, provider failure ও mobile-data cost test হবে। “Vision complete” বলার জন্য desktop + phone real-device path-এ evidence লাগবে; source module থাকা যথেষ্ট নয়।

### গৃহীত memory/brain সিদ্ধান্ত (ব্যবহারকারীর clarification অনুযায়ী)

- **Memory সম্পূর্ণ লোকাল কম্পিউটারে থাকবে**—local JSON/SQLite vault, character-specific scope ও durable backup; কোনো user fact বা conversation history-কে cloud storage-এ memory database হিসেবে পাঠানো হবে না। Gemini API-কে “brain” হিসেবে ব্যবহার করা যাবে, কিন্তু কেবল কাজের জন্য প্রয়োজনীয় minimal context এবং বিদ্যমান `cloud_memory` consent policy মেনে।
- **কোনো local LLM, local inference weights বা offline TTS যোগ করা হবে না—এটি বাধ্যতামূলক scope constraint।** Local orchestration, retrieval, persona state, policy checks ও memory service lightweight Python/code হবে; generative reasoning Gemini API/cloud-এ হবে। CI invariant-এ heavyweight local-model imports/dependencies নিষিদ্ধই থাকবে।
- “24/7 active” বাস্তবায়ন হবে background availability, durable recall, scheduled service/heartbeat ও event-driven reasoning হিসেবে—প্রতি সেকেন্ডে Gemini-কে call করা বা সারাক্ষণ mic/screen/camera capture হিসেবে নয়। Constant model polling খরচ/rate-limit/ব্যাটারি/privacy-র ঝুঁকি; কোনো proactive check-in থাকলে user-set interval, quiet hours, cancel switch ও budget/rate guard লাগবে।
- Screen/camera vision-এর জন্য local capture consent এবং cloud-এ frame পাঠানোর `cloud_vision` consent আলাদা থাকবে। User-এর স্পষ্ট live-view action/session ছাড়া capture loop চালু হবে না; consent revoke করলে পরবর্তী frame বন্ধ হবে। Gemini vision-এ কেবল নির্বাচিত frame/ন্যূনতম প্রয়োজনীয় context পাঠানো হবে, frame-কে দীর্ঘমেয়াদি memory-তে লেখা হবে না—যদি না user আলাদাভাবে তা চান ও memory consent দেন।
- প্রতিটি character-এর আলাদা persona prompt, character memory scope, tone/voice style ও behavior preference থাকবে। “রাগ/হাসি/ফিসফিস/দৃঢ়ভাবে disagree” persona expression হবে—অপমান, coercion বা unsafe advice নয়; ভুল/ঝুঁকিপূর্ণ plan দেখলে কারণ ব্যাখ্যা করে respectful disagreement/clarifying question দিতে পারবে। প্রকৃত হাসি/ফিসফিস/আবেগী audio কেবল cloud TTS provider-এর verified style-control capability থাকলে; না থাকলে text/normal cloud voice fallback, offline TTS নয়।

## 5. Mobile data / WAN connectivity — source diagnosis ও code fix

### প্রমাণিত blocker

- `core/mobile/mobile_bridge.py::_load_config`: fresh defaults `anywhere_internet_mode=False` ও `anywhere_internet_mode_user_opt_in=False`; পুরোনো saved `True`-ও explicit opt-in marker না থাকলে নিরাপত্তার জন্য OFF হয়।
- `SonuMobileBridge.start()`: hybrid tunnel background worker কেবল **দুটো** flag সত্য হলে start হয়; `set_anywhere_internet_mode()` সেটি enable করতে পারে।
- Production-source search-এ ওই setter-এর কোনো UI call ছিল না; Settings → Apps mobile card-এ QR/APK/Unpair ছিল, Internet Mode switch ছিল না। তাই নতুন install-এ tunnel তৈরি হয়নি এবং QR-এর primary URL LAN IP-ই থেকেছে। Mobile data দিয়ে সেই private LAN IP পৌঁছানো সম্ভব নয়।
- STUN probe/UDP responder metadata বা connectivity check; Android client-এর জন্য এটি authenticated control/audio/video data-plane relay নয়। বাস্তব remote data path হিসেবে এই version-এ HTTPS tunnel-ই ধরে test করতে হবে।

### এই turn-এ করা source changes

1. `ui.py`: Settings → Apps → Sonu Mobile Connect-এ **Enable/Disable Anywhere Internet** action; enable করার আগে tunnel/remote exposure নিয়ে confirmation; tunnel starting/ready/unavailable state দেখায়। Screen/camera/microphone capture আলাদা—UI copy-তে তা স্পষ্ট।
2. `core/mobile/mobile_bridge.py::get_pairing_url()`: user explicit Internet Mode চালু করেছেন কিন্তু HTTPS WAN route এখনও না এলে RuntimeError; LAN-only QR-এ নীরব fallback বন্ধ।
3. `ui.py::open_mobile_connect_modal`: remote route না এলে QR/URL গোপন রেখে HTTPS tunnel-এর অপেক্ষা; route READY হলে QR পুনরায় render; LAN-only state স্পষ্ট। Copy-link action-ও readiness error দেখায়।
4. নতুন test `tests/test_mobile_anywhere_internet_mode.py`: default OFF, explicit enable, tunnel-ready হওয়ার আগে fail-closed QR, HTTPS route ready হলে remote QR, disable হলে LAN route—এসব যাচাই করে।

### সীমা ও বাস্তব acceptance

- Log attachment-গুলো redacted; এই নির্দিষ্ট user session-এর root cause হিসেবে শুধু ওই logs-কে দায়ী করা যাবে না। উপরের blocker fresh-install source path-এ reproducible।
- `trycloudflare.com` quick tunnel-এর URL ephemeral হতে পারে; desktop PC চালু/online থাকা চাই এবং Cloudflare edge/service available হতে হবে। এটি persistent server, SLA বা 24/7 guarantee নয়। দীর্ঘমেয়াদি always-available remote access চাইলে stable named tunnel/managed relay, credential policy ও cost/ownership সিদ্ধান্ত আলাদা phase।
- Acceptance matrix: (a) PC home Wi‑Fi + phone same Wi‑Fi; (b) PC Wi‑Fi + phone cellular/mobile data; (c) PC ও phone আলাদা public network; (d) phone Wi‑Fi↔cellular switch; (e) PC restart/tunnel URL rotation; (f) relay/tunnel outage, internet lost/recovered, QR before/after ready; (g) remote requests HTTPS + signed/HMAC/replay protections; (h) Internet Mode OFF-এ কোনো WAN tunnel নয়। Pairing, WebSocket, control, voice, camera ও screen আলাদা result হিসেবে রিপোর্ট করতে হবে।

### Privacy-safe observability

Raw pairing URL, token, HMAC, secret, user content, screen/camera frame বা tunnel hostname log করবেন না। Sanitized fields: `internet_mode=off/on`, `route_class=lan/https/none`, `tunnel_state=starting/ready/unavailable`, `network_type=wifi/cellular`, `attempt_stage=resolve/connect/handshake/http/ws/rdv`, HTTP status/error class ও elapsed time। তবেই আগামী warning log root cause নির্ণয়ে ব্যবহারযোগ্য হবে।

## 6. Proposed phased delivery, exit gates ও ownership

| Phase | কাজ | Exit criteria |
|---|---|---|
| **0 — Baseline & safety** | Canonical source/entry point inventory; config migration; consent + data-flow map; golden task corpus; provider capability list; version lock | baseline tests, known gaps ও test commands লিখিত; no secret/consent bypass; version `2.7.6`/`20706` অপরিবর্তিত |
| **1 — Remote route blocker** | এই turn-এর explicit toggle/fail-closed QR regression; sanitized route diagnostics | focused tests pass; default OFF; physical cellular↔Wi‑Fi pairing matrix pass; Android APK same `versionName`/`versionCode` |
| **2 — Project topic contract** | immutable brief, topic/domain/formats/constraints, explicit handoffs; contract-aware manifest/validator; clarification gate; task-scoped state | golden corpus pass; wrong-domain/extra artifact causes failure; correct approved topic/format only; path escape rejected |
| **3 — Memory availability** | local service lifecycle, event queue, status/heartbeat, backup/restore, retention/deletion, cloud consent | restart/offline/reboot/forget tests pass; memory persists without voice/UI session; JSON/SQLite are reconciled; provider receives no saved-memory context when `cloud_memory` is OFF; no capture implied |
| **4 — Vision production integration** | wire existing capture providers through explicit consent and source adapters; stop/revoke/retention and mobile-data pacing | PC + Android device tests; no capture by default; revoke stops future frames; stale/denied/error states visible; transfer only with relevant consent |
| **5 — Media + Office modularization** | existing `media_studio_tools`/`media_apk_engine` contracts split behind facade; Office router; PDF creator; provider capability checks; Bangla fonts/rendering | old action compatibility tests pass; each requested media/doc format opens/decodes; generated output matches brief; optional deps remain lazy |
| **6 — Coding engineering safety** | current `projects.py` stages reuse; typed coding context; command allowlist/sandbox; capped debug retries; build/reviewer evidence | project builds/tests in sandbox; no arbitrary host command/dependency install; fixer never reports success without passing required checks |
| **7 — Release & device acceptance** | current-head Windows CI, Android debug validation APK, separate production-signed upgrade-compatible APK, manual upgrade/device matrix, PR status | artifact commit SHA verified; debug vs production signing clearly labeled; version metadata exact; physical device and user-visible QA evidence saved; unresolved items remain open |

## 7. Definition of done (সব domain-এর জন্য)

কোনো feature “complete” বলার আগে সবগুলো প্রযোজ্য gate পাস লাগবে: (1) unit/regression tests, (2) integration/network/provider test, (3) real file/DB/artifact content validation, (4) user consent/permission denial ও revoke test, (5) UI success ও failure state, (6) current-branch build/CI result, এবং (7) সংশ্লিষ্ট physical device বা target OS acceptance। Automated test pass ≠ live provider success; APK compile ≠ install/upgrade/device pairing; valid extension ≠ correct topic; SQLite write ≠ 24/7 service uptime।

## 8. Evidence limitations / workspace safety

- Supplied logs are privacy-redacted placeholders and cannot establish event-level cause; `/tmp/arena-coding-uploads/` was absent during the scan.
- Current workspace regression run on 2026-12-16 UTC: **806 passed, 8 skipped, 2 subtests passed**. Focused final pairing check: **2 passed**. Automated test pass is not device acceptance.
- GitHub Windows/Android artifacts at commit `5a60433c374e5d39e0ff9eac8a4665286140e866` were successful but predate the reconciled workspace changes; they are not current-source builds. Both `gh run view` results confirm that exact `headSha`; `gh run download` reached the Actions artifact redirect but ended with EOF at its storage host, so contents could not be inspected in this sandbox.
- The original shallow checkout tracked only `README.md`, while the project source files were present as untracked workspace content. Safely fetched the merged PR head, populated the Git index from that commit without writing to the worktree, and advanced the existing branch ref as a fast-forward. The implementation was committed to the same branch as `051117a` and pushed; follow-up PR #3 is open. No `clean` or destructive worktree reset was used.
- Android production signing secret চাইতে হবে না; validation/debug APK ও production-signed, upgrade-compatible APK আলাদা artifact এবং acceptance gate।
