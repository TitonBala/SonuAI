# SonuAI v2.7.6 — Comprehensive Static Audit (বাংলা)

- **তারিখ:** 2026-12-16
- **Branch:** `arena/b9dad407-sonuai`
- **Git base commit:** `2d9222c05c0ff7c84daff73acedcddd2364ae15e`
- **Audit target:** historical source commit `0845e5e3312fc8bef02fe6da7f0d4d7bf4801987` on active `arena/b9dad407-sonuai`; এতে privacy, mobile-memory, chat-style ও deletion follow-up source/test updates অন্তর্ভুক্ত, কিন্তু পরবর্তী cumulative working-tree fixes নয়।
- **সঙ্গী আর্কিটেকচার:** [`SonuAI_v2.7.6_Full_3D_Architecture.html`](../SonuAI_v2.7.6_Full_3D_Architecture.html)

> **সীমা ও প্রমাণের মানদণ্ড:** এটি repository-wide inventory এবং cross-cutting path-গুলোর source-based static audit; 246টি Python file-এর প্রত্যেকটি line-by-line formal security review নয়। File/route উপস্থিতি runtime success প্রমাণ করে না। Report-এর finding-গুলো baseline source commit `0845e5e`-এর line-reference-এ লেখা; পরবর্তী working tree-তে `core/security/safe_http.py`, tunnel/auth, logging/redaction, Android secret/backup policy, Studio validation ও audio/screen source-এ পরিবর্তন হয়েছে। তাই নিচের finding-কে current/unfixed হিসেবে ধরে নেওয়ার আগে current code re-audit করুন। Latest source/test verdict ও exact test log [`SONUAI_V2.7.6_STATUS.md`](SONUAI_V2.7.6_STATUS.md)-এ আছে। কোনো raw log, tunnel URL, credential বা নির্দিষ্ট user query এখানে রাখা হয়নি। এই static report release approval, live-provider/device acceptance বা full security review নয়।

## সারসংক্ষেপ

সবচেয়ে আগে triage করা উচিত **web-search URL fetch-এর SSRF boundary**, **Android cleartext ও pairing-secret storage**, **bridge-এর default WAN/tunnel/firewall exposure**, **স্বয়ংক্রিয়ভাবে নামানো tunnel binary-র integrity check**, **user data-এর logging**, এবং **memory-at-rest encryption/backup retention**। এগুলোর source path আছে; কোনো exploit বা real-device compromise পরীক্ষা করা হয়নি।

0845e5e-এর পর cumulative working-tree corrections-এ local memory default/`cloud_memory` consent gating, embedding key header, mobile prompt context, linked-memory delete/backup invalidation, camera/provider consent, Rose chat customization, safe URL fetching, tunnel/pairing/log hardening, Android secret/backup controls, Studio deliverable validation, এবং বর্তমান audio OFF epoch/Live PC Screen adaptive quality পরিবর্তন আছে। Targeted mocked/temp tests pass করেছে; provider retention, at-rest encryption ও hardware/device behavior এখনও acceptance-needed। Security finding-গুলোকে corrected বা closed বলার আগে current source/tests ও platform acceptance পুনরায় মিলিয়ে নিন।

অন্য গুরুত্বপূর্ণ logic/quality gap-এর মধ্যে আছে: Studio deliverable validator-এর workspace/domain boundary না মানা; task supervisor-এর OCR API mismatch; web search-এর model-aware key API mismatch; compare fallback-এ citation/relevance validation না থাকা; এবং planner prompt-এর rule/example drift। Custom mobile crypto-কে design-review item বলা হয়েছে—প্রমাণিত exploit নয়।

**Historical full regression retest (source state at that time): 455 passed, 53 failed, 3 skipped, 19 collection errors; NOT GREEN.** Cumulative working-tree latest full run: **490 passed, 47 failed, 3 skipped, 19 collection errors**; current run evidence/limits [`SONUAI_V2.7.6_STATUS.md`](SONUAI_V2.7.6_STATUS.md)-এ। PR #2 open, v2.7.6 tag/GitHub Release নেই। পুরোনো Windows installer CI exact source commit `0845e5e`-এ pass করেছে, current-tree build নয়।

**P0 confirmed finding নেই (এই historical audit snapshot-এ)।** নিচের P1/P2-গুলো base-commit-এ source findings; cumulative working tree-তে কিছু remediation আছে, তাই বর্তমান open/closed state status document ও fresh review থেকে নির্ধারণ করুন। Platform/device acceptance ছাড়া remediation-এর runtime success প্রমাণিত নয়।

### Severity

- **P1 — উচ্চ:** privacy/security boundary বা false assurance-এর উল্লেখযোগ্য ঝুঁকি; public/device acceptance-এর আগে সমাধান বা লিখিত সিদ্ধান্ত দরকার।
- **P2 — মাঝারি:** reproducible logic, reliability, data-retention বা capability-claim gap; পরবর্তী release gate-এ ঠিক করা উচিত।
- **P3 — নিম্ন:** এখানে আলাদা P3 defect নথিভুক্ত করা হয়নি।

## Source-verified findings

### F-01 · P1 — URL-ভিত্তিক web search-এ SSRF প্রতিরোধ নেই

**প্রমাণ:** `actions/web_search.py:61–75` user/tool-প্রদত্ত URL-এ সরাসরি `urllib.request.urlopen()` চালায়। `actions/web_search.py:292–302` search query থেকে `http://` বা `https://` URL বের করে ওই fetch path-এ পাঠায়। এ path-এ public-host allowlist, DNS/IP range check, redirect-এর পর পুনঃযাচাই বা loopback/private/link-local block নেই।

**প্রভাব:** `web_search` tool-এ এমন URL গেলে desktop-এর loopback/private service বা cloud metadata-ধরনের অভ্যন্তরীণ endpoint-এ request পৌঁছাতে পারে; redirect-ও একই boundary অতিক্রম করতে পারে। ফিরতি response model/tool output-এ চলে যেতে পারে। **এ audit-এ internal endpoint-এ request পাঠানো বা exploit করা হয়নি।**

**সুপারিশ:** request-এর আগে hostname resolve করে loopback, RFC1918, link-local, multicast ও reserved IP reject করুন; redirect সীমিত করে প্রতিটি redirect target আবার validate করুন; DNS rebinding এড়াতে যাচাইকৃত address-এ সংযোগ pin করুন। Project reference fetch-এ থাকা public-URL guard-কে shared, tested safe-fetch helper হিসেবে ব্যবহার করা যেতে পারে।

### F-02 · P1 — Android cleartext নীতি comment-এর চেয়ে অনেক বিস্তৃত

**প্রমাণ:** `mobile_app/res/xml/network_security_config.xml:3–17`-এ private LAN-এর জন্য লেখা comment থাকলেও `<base-config cleartextTrafficPermitted="true">` সব host-এ HTTP অনুমোদন করে; পরে কেবল কয়েকটি নির্দিষ্ট relay/tunnel domain-এ cleartext নিষিদ্ধ। `mobile_app/AndroidManifest.xml:105–115`-এও `usesCleartextTraffic="true"` আছে। `SonuBridgeService.java:191–205` pairing token `X-Sonu-Token` request header-এ বসায়।

**প্রভাব:** তালিকাভুক্ত exception-এর বাইরে HTTP ব্যবহার হলে token, control request বা অন্য payload network path-এ cleartext হতে পারে। LAN-only intent config-এ enforce হয়নি।

**সুপারিশ:** TLS-কে default করুন; cleartext exception-গুলো যাচাইকৃত প্রয়োজনীয় endpoint-এ সর্বনিম্ন রাখুন। LAN pairing-এর জন্য certificate/pinning বা অন্য authenticated secure transport নকশা করুন; public/tunnel ও LAN path আলাদা test matrix-এ যাচাই করুন।

### F-03 · P1 — Android pairing secret app-private, কিন্তু encrypted নয়; backup scope খোলা

**প্রমাণ:** `SonuBridgeService.java:308–319` `pair_token`, `pair_id`, `secret_key_hex` `MODE_PRIVATE` `SharedPreferences("sonu_prefs")` থেকে পড়ে; `SonuBridgeService.java:544–552` একই store-এ লেখে। `MODE_PRIVATE` app sandbox বোঝায়, at-rest encryption নয়। `AndroidManifest.xml:109–115`-এ `allowBackup="true"`; এই review-তে `mobile_app/res`-এ pairing preference বাদ দেওয়া backup/data-extraction rule পাওয়া যায়নি। Token header-এর প্রমাণ F-02-তে আছে।

**প্রভাব:** app-private sandbox-এর বাইরে থাকা backup/debug/root/compromised-device পরিস্থিতিতে pairing credential exposure-এর ঝুঁকি থাকে। **Android backup সত্যিই এই credential অন্তর্ভুক্ত করেছে—এটি device test ছাড়া নিশ্চিত বলা হচ্ছে না।**

**সুপারিশ:** Android Keystore-ভিত্তিক encrypted preferences বা সমতুল্য secret store ব্যবহার করুন; backup disable করুন বা secret-bearing preference স্পষ্টভাবে exclude করুন; unpair/revoke-এ token ও secret rotation/overwrite পরীক্ষা করুন। Backup/restore ও upgrade acceptance Android device-এ চালান।

### F-04 · P1 — Mobile bridge default-এ সব interface-এ bind ও WAN tunnel শুরু করতে পারে

**প্রমাণ:** `core/mobile/mobile_bridge.py:581–589` default config-এ `anywhere_internet_mode=True`; `1166–1179` HTTP server-কে `0.0.0.0`-এ bind করে; `1190–1205` Windows firewall check, UDP discovery এবং Internet mode enabled থাকলে `start_background(..., enable_cloud_tunnel=True)` চালায়। Firewall rule `core/mobile/mobile_bridge.py:225–259`-এ `private,public,domain`—সব profile-এর জন্য allow করা হয়। `core/mobile/mobile_bridge.py:698–724`-এ HMAC/nonce optional; signature ও nonce দুটো অনুপস্থিত থাকলে valid pair token একাই request pass করতে পারে।

**প্রভাব:** local service, inbound firewall rule ও public tunnel একই lifecycle-এ যুক্ত। ব্যবহারকারী Internet mode স্পষ্টভাবে চালু না করলেও fresh/default config-এ network exposure হতে পারে। Pair token-ই তখন প্রধান bearer credential; cleartext boundary-র ঝুঁকি F-02-তে নথিভুক্ত।

**সুপারিশ:** default Internet mode OFF করুন; tunnel/firewall enable করতে আলাদা, ব্যাখ্যাসহ user opt-in নিন; firewall rule private profile-এ সীমিত করুন; সম্ভব হলে bridge loopback/private interface-এ bind করুন। Remote route-এ signed request বাধ্যতামূলক করুন, pairing/token rotation যোগ করুন এবং service stop করলে tunnel process/worker সম্পূর্ণ বন্ধ হয়—এটি automated lifecycle test-এ নিশ্চিত করুন।

### F-05 · P1 — Tunnel executable auto-download-এর পর cryptographic integrity যাচাই নেই

**প্রমাণ:** `core/mobile/cloud_tunnel.py:38–42` “latest” release URL নির্ধারণ করে। `153–177` cache-এ না পেলে Windows-এ download করে কেবল file size threshold পরীক্ষা করে; SHA-256 pin, release signature বা Authenticode validation নেই। `441–469`-এ background tunnel launch-এর আগে auto-download path আহ্বান করা হয়; `366–393` downloaded binary-সহ subprocess চালায়। SSH fallback `480–488`-এ `StrictHostKeyChecking=no` এবং null known-hosts file ব্যবহার করে।

**প্রভাব:** HTTPS download transport হলেও artifact identity/version যাচাই হয় না; পরিবর্তিত বা ভুল binary চালানোর supply-chain ঝুঁকি থাকে। SSH fallback-এ host key যাচাইও নিষ্ক্রিয়। কোনো malicious download বা MITM এই audit-এ ঘটেনি।

**সুপারিশ:** “latest” নয়, version-pinned release ব্যবহার করুন; trusted digest/signature/AuthentiCode verify না হলে file execute করবেন না; temporary file যাচাই শেষে atomic install করুন। SSH fallback রাখলে host-key pinning/verification যোগ করুন বা এটি opt-in করুন।

### F-06 · P1 baseline finding — Memory provider transfer consent/key handling (active-branch correction implemented)

**Baseline source evidence:** আগের `memory/lifelong_engine.py` path-এ `importance >= 5`, production `backup_dir`, ও async embedding চালু থাকলে fact text Google embedding API-তে যেত; পৃথক cloud-memory consent ছিল না এবং API key URL query-তে যুক্ত ছিল। `main.py` automatic conversation extraction-ও `memory` opt-in-এ Gemini/Groq provider route-এ conversation excerpt পাঠাত। Local memory save/capture consent-কে provider-transfer consent হিসেবে ব্যাখ্যা করা user-facing UI-তে স্পষ্ট ছিল না.

**2026-12-16 correction in active branch (source commit `0845e5e`):** `core/privacy/consent.py`-তে `cloud_memory` control যোগ হয়েছে; `user_profile.py` fresh profile-এ OFF; `ui.py`-তে saved facts, selected conversation text, prompt/recall, extraction ও embeddings provider-এ যাওয়ার ব্যাখ্যাসহ আলাদা toggle ও status আছে। `main.py` automatic extraction চালাতে `memory` ও `cloud_memory`—দুটোই চায় এবং revocation-এ queued/stale work invalidates করে; `memory_manager.should_extract_memory()`/`extract_memory()` নিজেরাও provider call-এর আগে consent recheck করে। `format_memory_for_prompt(..., for_provider=True)` এবং mobile prompt/recall path cloud-memory OFF থাকলে facts provider context-এ দেয় না। Query/fact embeddings explicit cloud-memory opt-in-এ চলে; `memory/lifelong_engine.py` send-এর আগে/পরে recheck করে এবং `x-goog-api-key` header ব্যবহার করে, URL-এ key নয়। High-importance/backup/async embedding selection এখনও প্রযোজ্য; কোনো live provider request করা হয়নি।

**অবশিষ্ট ঝুঁকি/acceptance:** ইতিমধ্যে শুরু হওয়া network request consent revoke করলেও বাতিল করা যায় না; extraction revocation-এর পর stale result persist করে না, embedding response revoke হওয়ার পর cache/DB-তে যায় না। Explicit forget/clear pre-delete backup purge এখন implemented (F-08); scheduled backup retention, memory-at-rest encryption ও provider retention এখনও আলাদা সিদ্ধান্ত। Regression tests-এ OFF/cache-hit/consent-race no-network, opted-in header, provider-prompt/recall gating ও automatic extraction provider-stage gating mock করা হয়েছে। Fresh profile ও real Windows UI/provider acceptance দরকার।

### F-07 · P1 — Log redaction free text, result/error ও tunnel URL ঢাকে না

**প্রমাণ:** `main.py:7005` application startup-এ `setup_logger(get_user_data_dir())` ডাকে; `logger.py:66–85` stdout/stderr-কে timestamped log file-এ tee করে। `logger.py:99–107`-এর `log_tool()` args-এর কিছু key redact করে, কিন্তু result/error string raw-ভাবে যোগ করে। `_redact()` `logger.py:112–130`-এ সীমিত key-name matching করে; free-text query, URL, nested value depth 3-এর পর আর redact হয় না। `actions/web_search.py:280–302` query ও fetched URL print করে। `core/mobile/cloud_tunnel.py:432` tunnel URL stdout-এ print করে; logger চালু থাকলে stdout log file-এও যায়।

**প্রভাব:** user query, tool result/error, token-সদৃশ text বা transient public tunnel locator persistent log-এ থেকে যেতে পারে। একাধিক output path থাকায় শুধু `log_tool(args)` sanitization যথেষ্ট নয়।

**সুপারিশ:** default-এ conversation/query/body/URL raw log করবেন না; structured event allowlist ব্যবহার করুন; secrets ও URL host/token redaction সব log sink-এ centralize করুন; logs-এর retention ও export policy নির্ধারণ করুন। Existing logs ব্যবহার করার আগে sensitive content review ও safe deletion policy দিন।

## P2: correctness, data retention ও claim-drift

### F-08 · P2 baseline finding — `forget`/`clear` backup থেকে deleted fact ফিরিয়ে আনতে পারত (সংশোধিত)

**Baseline evidence:** আগের `forget()`/`clear_memory()` live JSON/SQLite ও FTS rows সরালেও `.db.gz` recovery snapshots রেখে দিত। DB হারালে restore path পুরোনো snapshot থেকে deleted fact ফিরিয়ে আনতে পারত। এটি temporary directory-তে reproduce করা হয়েছিল; কোনো real user memory/vault পড়া বা পরিবর্তন করা হয়নি।

**Current correction:** explicit fact/category/all-memory deletion প্রথমে missing DB থাকলে available recovery artifact থেকে DB restore করে, তারপর সব pre-delete `lifelong_backup_*.db.gz`, interrupted `.snap_*` temp এবং vault-এর stray `.db` artifacts invalidate করে। Invalidation ব্যর্থ হলে SQLite mutation শুরু হয় না এবং `MemoryDeletionPersistenceError` caller-কে ফেরত দেয়। Row না থাকলেও stale snapshot থাকলে তা refresh করা হয়; delete-এর পর নতুন verified-যোগ্য snapshot best-effort তৈরি হয়। Per-fact forget matching monthly chapter ও stale/orphaned FTS entry সরায়; category clear mixed-category chapter হওয়ায় scope-এর সব chapter সরায়, কিন্তু অন্য category-র fact rows রাখে। JSON-এ অনুপস্থিত DB-only category এখন clear হয়; JSON/mobile/SQLite/snapshot failure-এ `forget`/`clear_memory` পূর্ণ success দাবি করে না।

**Fresh regression evidence (temporary data only):** `tests/test_memory_deletion_backups.py` tests deleted fact-এর পুরোনো snapshot restore, missing DB থেকে snapshot restore করে deletion, live DB-তে row আগেই না থাকলেও stale snapshot/FTS cleanup, category clear-এর chapter removal ও unrelated fact retention, এবং snapshot unlink failure-এ DB mutation abort যাচাই করেছে। `tests/test_memory_deletion_reporting.py` DB-only category ও backup-only category clear, JSON/DB partial failure reporting পরীক্ষা করেছে। কোনো real vault ব্যবহার করা হয়নি।

**Remaining risk:** post-delete snapshot creation recovery availability-এর জন্য best-effort; failure হলে stale pre-delete copies আগেই purge হয়ে গেছে, তাই deleted fact resurrection ঠেকানোর correctness বজায় থাকে। Gzip/JSON/SQLite at-rest encryption, broader backup retention, uninstall behavior এবং filesystem-level secure erasure আলাদা unresolved policy; ordinary unlink physical-media secure erase নিশ্চিত করে না।

### F-09 · P2 — Local memory JSON/SQLite ও gzip backup-এ application-level encryption নেই

**প্রমাণ:** `memory/memory_manager.py:249–259` memory JSON plain JSON bytes হিসেবে লেখে। `memory/lifelong_engine.py:438–490` SQLite snapshot নিয়ে gzip করে; এখানে encryption layer নেই। `core/storage/paths.py` directory permission সীমিত করে, কিন্তু তা file-content encryption নয়।

**প্রভাব:** OS account/profile access boundary ভাঙলে sensitive facts ও backup সরাসরি পড়া যায়। gzip compression-কে encryption হিসেবে ধরা যাবে না। Windows DPAPI key-storage coverage memory database-এ স্বয়ংক্রিয়ভাবে প্রযোজ্য নয়।

**সুপারিশ:** memory-at-rest encryption ও backup encryption-এর threat model স্থির করুন; per-user key protection ও recovery behavior নকশা করুন। Encryption সম্ভব না হলে UI-তে plaintext/local profile boundary, backup location ও uninstall/retention behavior পরিষ্কার করুন।

### F-10 · P2 — Studio deliverable validator workspace boundary ও expected domain enforce করে না

**প্রমাণ:** `core/studio/agent_protocol.py:27–59` `expected_domain` parameter থাকলেও validation-এ ব্যবহার করে না; absolute artifact path গ্রহণ করে এবং workspace-এর বাইরে resolve হলেও line 55–57-এ absolute path-কে verified list-এ যোগ করে। `projects.py:2774–2781` এই function-এ `expected_domain=domain_type` পাঠিয়ে ফেরত আসা list-কে deliverable count/entry point-এ ব্যবহার করে।

**পুনরুৎপাদন:** temporary workspace-এর বাইরে তৈরি অস্থায়ী, non-empty file `expected_domain="android_apk"` দিয়েও `validate_deliverables()`-এ গ্রহণ হয়েছে। কোনো real project file পরিবর্তন বা real user file পড়া হয়নি।

**প্রভাব:** ভুল domain-এর artifact বা workspace-এর বাইরের file “verified deliverable” হিসেবে রিপোর্ট হতে পারে; size/existence check ভুল success signal দেয়।

**সুপারিশ:** `resolve()`-এর পর path-কে workspace root-এর descendant হিসেবে বাধ্যতামূলক করুন; symlink escape block করুন; expected domain অনুযায়ী allowed extension/content/signature validate করুন; empty fallback scan-ও recursive/domain-aware করুন।

### F-11 · P2 — Conditional task-stop screen OCR caller/module API মেলে না

**প্রমাণ:** `core/automation/task_supervisor.py:901–930` `from vision import ocr_engine` করে module-level `read_screen_text()` খোঁজে; `hasattr` false হলে screen text পাওয়া যায় না, exception-ও swallow হয়। `vision/ocr_engine.py:19–52, 51–87`-এ বাস্তব API হলো `OCREngine.extract(frame)`; module-level `read_screen_text` নেই।

**প্রভাব:** tool result-এর text-এ target needle না থাকলে optional screen-OCR branch conditional stop ঘটাতে পারে না। Stop logic সম্পূর্ণ বন্ধ নয়—tool-output match path `task_supervisor.py:903–907` এখনও আছে।

**সুপারিশ:** supervisor-কে frame provider + `OCREngine` instance-এ wire করুন; consent, OCR readiness, language ও failure state explicit করুন; screen text target present/absent এবং OCR unavailable case-এ regression test যোগ করুন।

### F-12 · P2 — Web search-এর model-aware key call বর্তমান API signature-এর সঙ্গে অসামঞ্জস্যপূর্ণ

**প্রমাণ:** `actions/web_search.py:111–119` `_ak.next_key(model=mdl)` ডাকে এবং TypeError হলে `_get_api_key()` fallback করে। `143–151` `_ak.mark_exhausted(key, model=mdl)` ডাকে, কিন্তু TypeError নীরবে swallow করে। `api_keys.py:94–104`-এ `mark_exhausted(key)` ও `next_key()` কোনো `model` parameter নেয় না।

**প্রভাব:** search পুরোপুরি বন্ধ হয় না—TypeError fallback-এ সাধারণ `next_key()` ব্যবহৃত হয় এবং 429 হলে global cooldown থাকে। কিন্তু model-aware key rotation/exhaustion বাস্তবে প্রয়োগ হয় না; কোডের প্রত্যাশা ও helper contract আলাদা।

**সুপারিশ:** API signature এক করুন বা search-কে বর্তমান key manager contract-এ আনুন; model/key cooldown-কে explicit state হিসেবে test করুন; TypeError/mark failure নীরবে গিলে না ফেলে structured diagnostic দিন।

### F-13 · P2 — Compare fallback citation বাদ দেয় এবং empty ফলকেও completion হিসেবে ফেরায়

**প্রমাণ:** `actions/web_search.py:241–259` Gemini compare ব্যর্থ হলে item-ভিত্তিক DDG search করে শুধু snippet append করে; result-এর URL/source output-এ যোগ করে না। কোনো snippet না থাকলেও generic comparison heading ও item label ফেরত আসে। Caller `actions/web_search.py:286–290` result-কে `Compare done` বলে ফেরায়।

**প্রভাব:** ব্যবহারকারী উৎস যাচাই করতে পারেন না; query/aspect-এর সঙ্গে snippet-এর প্রাসঙ্গিকতা যাচাই হয় না; empty/error fallback-ও দেখতে সম্পূর্ণ তুলনার মতো লাগতে পারে।

**সুপারিশ:** fallback-এ source URL, title, fetch/error status ও per-item result count রাখুন; no-result/error-এ स्पष्ट failure বলুন; factual comparison prose তৈরি না করে citations-সহ snippets দিন বা abstain করুন।

### F-14 · P2 — Planner safety rule এবং examples/tool description একে অপরের সঙ্গে বিরোধী

**প্রমাণ:** `agent/planner.py:21–28` background plan-এ `cmd_control` নিষিদ্ধ বলে, কিন্তু `175–182` research example-এর শেষে `cmd_control` ব্যবহার করে। `55–60` file-controller action description-এ `largest` নেই, অথচ `188–192` example-এ `action: largest` আছে। Backend-এ `actions/file_controller.py:1006–1027` largest-file helper এবং `1267–1272` action branch আছে—তাই `largest` backend-এ অকার্যকর নয়; drift-টি planner-facing schema/example-এ।

**প্রভাব:** model contradictory instructions পায়; safety boundary এড়ানোর চেষ্টা বা exposed schema-তে নেই এমন action পাঠানোর সম্ভাবনা বাড়ে। `cmd_control`-এর prompt-level “blocked” নির্দেশ example-এ নিজেই ভঙ্গ হয়েছে।

**সুপারিশ:** planner prompt-কে runtime tool declaration থেকে generate করুন; প্রতিটি example-এর tool/action/schema static test-এ validate করুন; নিষিদ্ধ action example-এ আসা CI failure করুন।

### F-15 · P2 · Custom rendezvous crypto-র independent cryptographic design review দরকার

**প্রমাণ:** `mobile_app/src/ai/sonu/companion/HybridEdgeCrypto.java:63–88` SHA-256-উৎপন্ন block-কে XOR keystream হিসেবে ব্যবহার করে; `90–118` আলাদা HMAC-SHA256 tag যাচাই করে। এটি standard AEAD primitive নয়।

**মূল্যায়ন:** source-এ custom construction থাকা **নিজে exploit প্রমাণ করে না**; এই audit cryptanalysis করেনি। কিন্তু nonce, key derivation/domain separation, encrypt-then-MAC composition, versioning এবং interoperability behavior specialist review ছাড়া release claim-এর ভিত্তি হওয়া উচিত নয়।

**সুপারিশ:** সম্ভব হলে Android-এর audited AES-GCM/ChaCha20-Poly1305 AEAD ব্যবহার করুন; না হলে protocol-spec, KDF, nonce uniqueness ও tamper/replay test independent cryptographer দিয়ে review করান।

### F-16 · P2 · পুরোনো 3D map-এ source ও capability claim drift ছিল — এই task-এ সংশোধিত

**প্রমাণ ও সংশোধন:** পুরোনো upload করা HTML-এ structural scan-এ 28 node/39 edge/12 tour step পাওয়া যায়, কিন্তু HUD 7/29/36/9 দেখায়—count mismatch ছিল। কিছু node `core/brain/brain_upgrades.py`/`core/brain/brain.py` দেখিয়েছিল, যা বর্তমান tree-তে নেই। বর্তমান Android source-এ `MainActivity.ALL_29_FLAGSHIP_APPS` আছে (`mobile_app/src/ai/sonu/companion/MainActivity.java:1227`); Discord/CapCut/Spotify entries-ও আছে। Studio manifest 8 image + 7 video, 14+17 target future scope (`actions/studio_action_manifest.py:1–12,165–176`)।

**সংশোধন:** বর্তমান 3D HTML-এ 7 layers, 29 source-mapped components, 41 directional relationships, dynamic counters ও 12-step tour। C1–C9/Always-On/25-app/স্থির PCM-size/14+17 supported/100%/1080p claims বাদ বা qualifier-সহ করা হয়েছে; memory + cloud consent/data flow source-map-এ যোগ হয়েছে। Displayed file refs static scan-এ বিদ্যমান ছিল। Links source ownership/data-flow বোঝায়—runtime telemetry নয়।

**সুপারিশ:** নতুন architecture দাবি যোগ করার আগে source path, dispatcher/schema, test evidence ও platform acceptance আলাদা করে যাচাই করুন; diagram-কে release acceptance document হিসেবে ব্যবহার করবেন না।

### F-17 · P2 baseline finding — Mobile memory prompt integration নীরবে বাদ পড়ত (সংশোধিত)

**Baseline প্রমাণ:** `main.py` prompt builder `format_mobile_memory_for_prompt(limit=5)` কল করত; `core/mobile/mobile_memory_ingestor.py`-এর formatter-এ `limit` keyword ছিল না। `main.py`-এর broad `except Exception: pass` TypeError-টি গিলে নেওয়ায় mobile observations system prompt-এ যোগ হতো না, অথচ standalone formatter test pass করত।

**Correction:** formatter-এ keyword-only observation `limit` যোগ; main call `limit=5` অপরিবর্তিত; prompt-এ timestamped observations-কে “historical, not live screen view” বলা এবং app calibration-কে “last sync/may be stale” বলা হয়েছে। Mobile observation persist করতে `memory` + source `screen` opt-in লাগে; provider prompt/recall path-এ আলাদা `cloud_memory` opt-in-ও লাগে। Bridge `ui_summary` consent ছাড়া paired-device config/status-এ রাখে না এবং screen revocation-এ cached summary মুছে। Local state primary copy atomic write হয়; save/delete fail হলে API success দাবি করে না। প্রতিটি observation-এর `memory_key` local state-এ থাকে; `forget_memory(key, "notes")` linked mobile copy সরায়, `clear_memory("notes")` observations clear করে এবং full clear app calibration-ও সরায়।

**Test evidence:** mocked/temp-data tests `test_v260_mobile_app_calibrator_and_lifelong_screen_memory`, `test_mobile_memory_source_consent_is_rechecked_at_local_write_boundary`, `test_mobile_ui_summaries_are_screen_gated_on_save_and_status_read`, `test_mobile_memory_prompt_needs_cloud_opt_in_for_provider_context`, `test_mobile_memory_write_and_clear_failures_are_not_reported_as_success` এবং `test_forget_and_clear_memory_remove_linked_mobile_observations` path যাচাই করেছে। Follow-up tests canonical/legacy mirror write ও delete failures, failed-mirror retry reconciliation, এবং explicit forget/clear-এর backup/chapter/FTS cleanup-ও cover করে (F-08)। Referenced capture-artifact file deletion, backup schedule/retention policy এবং encryption এই change-এর অংশ নয়।

### F-18 · P2 baseline finding — Camera consent provider fallback boundary-তে পুনরায় যাচাই হতো না (সংশোধিত)

**Baseline evidence refinement:** `api_keys.vision_generate()`-এ cloud-vision consent আগে থেকেই ছিল, আর `VisionService` capture start/entry-তে camera consent পরীক্ষা করত; তাই “cloud consent নেই” বলা সঠিক হতো না। কিন্তু `vision/multimodal.py`-এর `ask(frame, ...)` নিজে camera consent recheck না করে provider setup/encode path-এ যেত। Capture-এর পর camera opt-out race হলে, cloud-vision flag ON থাকলেও ওই retained frame fallback call-এ যেতে পারত।

**Correction:** `vision/multimodal.py` now requires `camera_vision` (camera + cloud vision) before provider setup/encoding and passes `source="camera"` to `api_keys.vision_generate`. The provider helper rechecks both cloud-vision and source consent immediately before each Gemini request/retry and Groq fallback send; `screen_processor`, `vision_click`, and self-healing browser screenshot routes also pass their source. Mock regression makes camera consent revoke after client setup and confirms no model request is invoked. Real camera/provider revoke-race hardware test করা হয়নি।

## পুরোনো বনাম বর্তমান architecture — source-truth তুলনা

| দিক | পুরোনো upload করা নকশা | বর্তমান checkout ও হালনাগাদ map | সিদ্ধান্ত |
|---|---|---|---|
| Map counts | 7 deck বললেও HUD 29 node/36 edge/9 brain; structural scan 28 node/39 edge/12 tour | 7 layer, 29 source-mapped component, 41 relationship, 12-step tour; counters array থেকে update হয় | Dynamic counts/interactive tour রাখুন; old HUD mismatch বাদ দিন; count-কে runtime certification ভাববেন না। |
| Brain/vision | C1–C9 “Always-On Brain”, camera-first/latest frame/screen fallback claim; `core/brain/*` references | `main.py`, `core/vision/*`, `vision/*`; optional dependencies ও consent-নির্ভর capture/fallback; `core/brain` নেই | Conceptual layer রাখা যায়, কিন্তু nonexistent module/always-on/“সবসময় latest” claim বাদ। Camera + cloud-vision পৃথক consent জোর দিয়ে দেখান। |
| Memory | 5-minute flusher, 80-message compressor, 100-message C1–C3 component claims; local prompt handoff map-এ ছিল না | `memory_manager` + SQLite/FTS; mobile writes need memory+screen-source consent; `limit=5` provider prompt and recall also require separate cloud-memory opt-in; atomic local write/fail reporting; local forget/clear linked | persistent memory ও mobile context ধারণা রাখুন; actual source consent/provider boundary/time/limit/forget semantics দেখান। Feature names (C1–C9) বা timing source-verified না হলে ব্যবহার করবেন না। |
| Cloud transfer | Cloud-first positioning; cloud embeddings/extraction boundary অস্পষ্ট | `cloud_memory` ON না হলে auto-extraction/query/fact embedding provider-এ নয়; API key header-এ; cloud vision আলাদা | Cloud on-demand model রাখুন; local-only default, provider-specific disclosure, revoke check ও retention caveat বজায় রাখুন। |
| Android apps/audio | 25-app claim এবং fixed low-latency chunk narrative | Source array-তে 29 entries; PCM batches network/WebSocket path-এ বদলায় | Source counts ও actual batching code map করুন; latency/device success-এর জন্য benchmark/device acceptance চাই। |
| Studio/media | 12-action/GPU, 14 image + 17 video, bundled FFmpeg/1080p success assertions | Current manifest 8 image + 7 video; route success, dependencies, GPU/FFmpeg codec/device আলাদা করে যাচাই দরকার | 8+7 supported scope source-map করুন; 14+17 future target এবং quality/render acceptance আলাদা রাখুন। |
| Project build | 0-token/100%-accurate builder/reviewer/fixer/reporting claims | Project stages/validator/repair code conditional; workspace/domain false-verification issue documented in F-10 | Pipeline visualization রাখুন, কিন্তু success only fresh, in-workspace, domain-appropriate checks + artifact/runtime evidence-এ claim করুন। |
| Security/package | Permission-fixed/DPAPI/installer success একক “foundation” label-এ | Windows data/key storage, Android transport/pairing, bridge/tunnel, logs, installer পৃথক surfaces; একাধিক P1 risk এখনও খোলা | Security boundaries আলাদা করুন; একটি packaging claim দিয়ে পুরো system safe বোঝাবেন না। |

**রাখুন:** সাত-স্তরের overview, source links, search/scenario filtering, tour, dependency/data-flow edges—যদি current source ও test evidence-এ আপডেট হয়। **বাদ দিন:** C1–C9/Always-On, unverified metrics, 25-app, 12-action, 100%/zero-token/1080p/“fully works” claims এবং file presence-কে runtime proof বলা। **সংশোধন করুন:** memory consent/storage/recall/forget, cloud provider boundaries, stale observation semantics, device-specific capture, route manifest এবং project artifact validation।

## Current branch, release এবং CI evidence (2026-12-16)

- `HEAD` ও `origin/arena/b9dad407-sonuai` উভয়ই source commit `0845e5e3312fc8bef02fe6da7f0d4d7bf4801987`; PR **#2 OPEN**, base `main`, Windows check passing।
- Git tag নেই; GitHub Releases API-তে release নেই; `v2.7.6` release view “not found”। এই branch এখনো `main`-এ merge হয়নি। সুতরাং installer artifact তৈরি হলেও v2.7.6 প্রকাশিত/সম্পূর্ণ—এ দাবি করা যায় না।
- Windows Actions run `50080552007` (workflow_dispatch) এবং একই SHA-র PR check `50080556179` সফল। Onedir build, NSIS, silent install/uninstall smoke, installed payload file/hash verification এবং artifact upload pass করেছে।
- Artifact `SonuAI-V2.7.6-Windows-Installer`, ID `17131205649`, size **267,502,894 bytes**, GitHub artifact digest `sha256:fc55013b776a8a3114911330fd383c6230cc43e146d74a3429c84ec8fc974fcf`, expiry **2026-12-31 15:03:07 UTC**। এটি GitHub Actions archive-এর digest; final extracted `.exe`-এর independent local signature/hash verification নয়। Artifact expiry-এর আগে archive করতে হবে।
- CI silent install test interactive wizard, launch, standard-user upgrade/data preservation বা real user device acceptance করে না। Android APK checkout-এ নেই; Gradle/device/signing acceptance আলাদা।

## Redacted runtime observation — source finding নয়

সংযুক্ত log-টি কেবল redacted event-count/flow হিসেবে দেখা হয়েছে; report-এ raw line, user-specific query, tunnel URL বা credential নেই। Sample-এ Gemini 429-এর পর compare-completion marker দেখা গেছে; একবার tunnel-online event-ও ছিল। Live session-এ GoAway/close-1000/reconnect sequence দেখা গেছে, কিন্তু `main.py`/`core/session/fsm.py`-তে planned reconnect/park path আছে। তাই log একা reconnect-কে defect বা fallback answer-কে ভুল প্রমাণ করে না। এক compare fallback-এ context-এর সঙ্গে অমিল মনে হওয়া snippet দেখা গেলেও exact query বাদ রাখা হয়েছে এবং factual mismatch independentভাবে যাচাই করা হয়নি।

**Follow-up:** sanitized request ID, model/key slot index (secret নয়), HTTP status, result count/source count ও connection state structured telemetry-তে যোগ করুন; content, query, API key ও public tunnel locator log করবেন না।

## Validation ও সীমাবদ্ধতা

### Current focused follow-up (2026-12-16)

- Chat-style, cloud-memory consent, memory deletion/backup, mobile mirror ও `tests/test_memory.py` selection — **34 passed**; mobile privacy + V2.6 mobile-memory selection — **5 passed, 26 deselected**। Tests temporary data ও mocked provider/network-এ চলে।
- Edited source/tests-এ `compileall` — **PASS**; targeted trailing-whitespace scan — **clean**; `git diff --check` — **clean**। Rose chat customizer helpers test হয়েছে, Tk window/Windows font behavior manualভাবে চালানো হয়নি।

### Full pytest rerun (2026-12-16; non-green, headless Linux)

Python **3.11.2** Linux sandbox-এ missing Python packages `/tmp/sonu-release-testdeps` এবং pytest `/tmp/sonu-pytest`-এ বসিয়ে (repo-র বাইরে) full run চালানো হয়। দ্বিতীয় dependency-augmented run-এর exact result: **455 passed, 53 failed, 3 skipped, 19 errors in 126.96s**। 511 test execute হয়েছে; আরও 19টি module collection-এই থেমেছে। ফলে এটি full-suite PASS নয় এবং release gate পূরণ করে না। Log: `/tmp/sonuai-full-pytest-deps2.log` (workspace artifact নয়)। API-key environment variables unset ছিল; live provider call ইচ্ছাকৃতভাবে করা হয়নি।

**Triage classification (সব failure fix বা re-run হয়েছে—এমন নয়):**

- 19 collection errors এবং 53 failures-এর মধ্যে 38টি `ModuleNotFoundError: tkinter`-এ থেমেছে; UI/main import ও ঐতিহাসিক regression tests-এর assertions চালানো যায়নি। System-এ Tk/Tcl native runtime নেই; supported Windows Python/Tk environment প্রয়োজন।
- 5 failure `assets/mobile/SonuMobile-Companion.apk` missing হওয়ায়। Checkout-এ APK নেই; mobile source/build config থাকলেও Gradle wrapper নেই। APK release artifact হিসেবে scope-এর মধ্যে হলে signed artifact, hash/version/permissions/signature ও real-device test দরকার।
- 2 failure test-এর repository-বহির্ভূত sibling path `SonuAI_v2.1.2_Full_3D_Architecture.html` এবং `SonuAI_v2.2.0_Full_3D_Architecture.html` অনুপস্থিত। Test-গুলোকে versioned repo artifact-এ point বা historical-only assertion হিসেবে স্পষ্টভাবে retire করতে হবে।
- 5 capture/provider-boundary failures opt-in না থাকার কারণে নতুন fail-closed contract-এ ঘটেছে: 2 camera, 1 notification-memory, 1 mobile-mic WebSocket ও 1 cloud-vision fallback test। Code-এর consent gate দুর্বল না করে সংশ্লিষ্ট test-এ শুধু প্রয়োজনীয় consent test fixture-এ enable করে পুনরায় যাচাই করা দরকার। Opt-in-এর পরও fail করলে তবেই product defect classification।
- `SetupConfigTest` `ROOT` redirect করলেও `get_config_dir()` temp folder-এ patch করে না; run-এ user-data config-এ `test.json` তৈরি হয়েছিল। সেই exact empty `{}` artifact সরানো হয়েছে। Test isolation fix করতে হবে।
- `icons.py`-এর broad Pillow/ImageTk import handler Tkinter unavailable হলে PIL-only names-ও hide করে; `glyph_image()` `NameError: Image` দেয়। Optional Tk image adapter থেকে pure PIL renderer আলাদা করে regression fix করতে হবে।
- 1 wake-word/ONNX failure Linux-এ `PortAudio library not found`; native audio dependency unavailable। Windows/audio-capable runner-এ rerun বাকি।
- First dependency-augmented attempt ছিল **452 passed, 56 failed, 3 skipped, 19 errors**; দ্বিতীয়টিতে Python-level package dependency যোগের পর 455/53 হয়েছে। উন্নতি green status নয়। Skip reason `-rs` ছাড়া record করা হয়নি; next run-এ reason প্রকাশ আবশ্যক।

### Earlier audit validation (historical; current full run-এর বিকল্প নয়)

- `python -m compileall -q .` — **PASS**।
- `tests/test_version_consistency.py` — **5 passed**; `tests/test_storage_paths.py` — **6 passed**; `tests/test_mobile_pair_token.py` — **4 passed**; `tests/test_secret_storage_wiring.py` — **9 passed**।
- HTML stdlib parser — **PASS**; historical map: 30 unique DOM IDs; 7 layers, 29 nodes, 41 edges, 12 tour steps; 63 unique source references present; duplicate node/DOM ID বা dangling edge নেই। Inline JavaScript `node --check` — **PASS**। Browser Canvas/WebGL/tour rendering পরীক্ষা হয়নি।
- Original audit-এ temporary test data দিয়ে validator workspace escape এবং deleted fact backup-restore regression reproduce হয়েছিল। Backup resurrection F-08 correction/focused tests-এ addressed; F-10 validator finding এখনো open।
- Android APK/device pairing/backup/cleartext/audio, Windows interactive install/upgrade, GPU/FFmpeg render, live provider, tunnel exposure/teardown, SSRF exploit attempt এবং independent crypto review—এগুলো চালানো হয়নি।

## প্রস্তাবিত remediation ক্রম

1. **P1 boundary controls:** web-search safe fetch/redirect guard; Android cleartext ও pair-secret/backup policy; bridge WAN default/firewall scope; cloudflared signature/hash ও SSH host-key verification।
2. **P1 privacy controls:** logs থেকে transcript/query/result/tunnel URL বাদ বা redact; memory-at-rest/backup encryption-retention সিদ্ধান্ত; Windows UI/provider acceptance for separated cloud-memory consent।
3. **P2 correctness:** deliverable workspace/domain validation; task-supervisor OCR adapter; `api_keys`/web-search API contract; compare citation/error behavior; planner prompt/schema consistency। Explicit memory-delete backup resurrection regression F-08-এর follow-up-এ addressed, তবে full-suite/platform acceptance বাকি।
4. **P2 protocol/claims:** custom crypto independent review বা standard AEAD; Studio 8+7 routes-এর per-route success/failure tests; diagram/README/UI-তে শুধু evidence-backed capability ও benchmark।
5. **Acceptance gate:** pytest/development dependencies-সহ full regression; Android + Windows device/platform matrix; source changes-এর পর fresh Windows CI build এবং interactive install/upgrade/uninstall; network, privacy, backup/restore ও data deletion tests।

**উপসংহার:** বর্তমান source-এ বাস্তব কার্যকর module ও safeguards রয়েছে, কিন্তু বেশ কিছু high-impact privacy/network boundary ও correctness gap-ও আছে। 3D map এখন source-aligned reference; release-ready বা end-to-end success certificate নয়।