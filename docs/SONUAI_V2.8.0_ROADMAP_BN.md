# SonuAI v2.8.0 — প্রস্তাবিত next feature-release roadmap

**অবস্থা:** proposal only; feature code/branch/tag তৈরি বা version bump করা হয়নি।  
**শর্ত:** v2.7.6 release acceptance শেষ হওয়ার পরেই বাস্তবায়ন শুরু হবে। `core/version.py` এখনো `2.7.6`; এটিকে roadmap-এর জন্য আগাম পরিবর্তন করবেন না। SemVer-এ নতুন user-facing feature release হলে প্রস্তাবিত target `2.8.0` (`VERSION_CODE=20800`), কিন্তু target version ব্যবহারকারী/maintainer অনুমোদন করবে।

> **Release separation:** এই নথির feature-গুলো v2.7.6 release blocker-এর বিকল্প নয়। বর্তমান P1 privacy/network findings, full-suite failures, Windows manual acceptance বা Android artifact gap-কে “পরের সংস্করণে ঠিক করব” বলে রেখে v2.7.6 ship করা উচিত নয়। v2.7.6 release plan ও evidence: [`SONUAI_V2.7.6_FINAL_UPDATE_PLAN_BN.md`](SONUAI_V2.7.6_FINAL_UPDATE_PLAN_BN.md), বর্তমান ফল: [`SONUAI_V2.7.6_STATUS.md`](SONUAI_V2.7.6_STATUS.md)।

## লক্ষ্য ও design principles

**লক্ষ্য:** SonuAI-তে ব্যবহারকারী যেন এক জায়গা থেকে privacy, saved memory ও generated project output বুঝে নিয়ন্ত্রণ করতে পারেন; desktop–mobile কাজের বর্তমান consent boundary অক্ষুণ্ণ থাকে।

- local-only/fail-closed default; cloud transfer, capture ও notification আলাদা, দৃশ্যমান opt-in ছাড়া নয়;
- `main.py`, `memory/`, `core/privacy/`, `core/mobile/` ও `core/studio/`-এর বর্তমান canonical owner পুনর্ব্যবহার; duplicate brain/orchestrator/store নয়;
- backup/delete/export-এ canonical database, JSON, FTS/chapter, mobile mirror ও recoverable snapshot এক transaction-like policy-তে দেখা;
- project output শুধু user-approved workspace-এ; publish/send করা আলাদা explicit action, default-এ কখনো auto-publish নয়;
- every claim: contract → owner → permission → regression test → platform/device evidence;
- কোনো real `.Sonu_AI` vault data-তে migration/cleanup test নয়; temp fixture only।

## প্রস্তাবিত feature-set

### 1. Privacy & Memory Center — MVP / highest value

একটি নতুন Settings destination যেখানে ব্যবহারকারী দেখতে পারবেন:

- screen, camera, microphone, local memory, cloud-memory, cloud-vision, notification ও proactive briefing-এর পৃথক ON/OFF state;
- কোন source capture/provider route চাইছে—একটি concise “কী যাবে / কোথায় যাবে” confirmation, local-vs-cloud বিভাজন এবং session-এ active capture-এর দৃশ্যমান indicator;
- saved memory-এর search/filter (time, source, category), item preview, explicit forget/category clear/full clear, safe export এবং deletion/backup result;
- revocation দিলে pending/queued provider task invalidates হয়েছে কি না এবং camera/mic stream বন্ধ হয়েছে কি না—status, content/log নয়;
- policy স্থির হলে opt-in retention controls: duration, archive/backup behavior, uninstall behavior; secure erase দাবি নয়, যতক্ষণ না তা separately implemented/tested।

**Acceptance:** fresh profile-এ সব sensitive transfer/capture OFF; each capability independently toggle; OFF/revoked case-এ capture/network mock call শূন্য; revoke race-এ stale result persist নয়; delete/clear primary store, chapter/FTS, mobile mirror ও pre-delete backup থেকে আর restore হয় না; failure UI-তে honest; export explicit user action; tests temp data-তে; audit/log-এ user content/API key/tunnel locator নেই।

### 2. Studio Job Hub — transparent task history and safe artifacts

Studio-র 8 image + 7 video supported routes-কে সামনে রেখে:

- jobs list: queued/running/completed/failed/cancelled, start/finish time, chosen modality ও short error category;
- output preview, artifact open location, rerun/cancel, failed-step retry; task context minimal এবং user-controlled;
- each artifact-এর SHA-256/size/type/source task metadata; output path workspace boundary-এর বাইরে হলে reject;
- social output কেবল draft; user manually review/copy/send করবেন; no auto publish;
- unsupported route/dependency/codec হলে clear “not available” state, fabricated success নয়।

**Acceptance:** all current manifest routes-এর success/error fixtures; temporary workspace containment + symlink/traversal tests; retry idempotency/no duplicate output; cancel stops worker; no automatic network publish; actual media render tests on supported Windows/GPU-or-CPU matrix; artifact manifest matches files/hash. 14 image + 17 video count এই feature-এ স্বয়ংক্রিয়ভাবে ঘোষণা নয়—প্রতিটি নতুন action name/contract/test আলাদা approval প্রয়োজন।

### 3. SonuLink Connection & Permission Monitor — gated follow-up

Mobile companion-এর জন্য user-visible connection card:

- paired device name, LAN/remote mode, connection freshness, audio/camera/screen capability states;
- pairing/unpair/rotate credentials action, last reconnect reason, explicit per-source consent state;
- remote/WAN connection-এর আলাদা opt-in ও immediate stop; camera/microphone activity indicator;
- offline/limited-network state-এ fallback explanation; network destination ও data category disclosure।

**Hard dependency:** v2.7.6 release-এর আগে F-02–F-05 transport/secret/tunnel issues বন্ধ করতে হবে অথবা documented acceptable risk/mitigation। v2.8.0-এর connection monitor এই security fixes-এর বিকল্প নয়।

**Acceptance:** Android target matrix, LAN vs remote TLS, invalid/replayed request rejection, pairing rotation/unpair, process stop tears down listener/tunnel/worker, permission OFF means no frame/PCM/provider bytes, reconnect and device switching; Android backup/restore and standard Android permission prompt flows. No WAN mode by default unless the safe policy is deliberately approved.

## Release sequencing

| Milestone | কাজ | Exit gate |
|---|---|---|
| R0 — v2.7.6 close | P1 security/privacy, full test triage, current Windows interactive acceptance, Android deliverable decision, release note/hash/tag. | v2.7.6 release approved and published; current branch clean/merged as per maintainer process. |
| R1 — contracts | Approve privacy state machine, memory retention/export/delete behavior, Studio job schema, mobile destination/mode policy. | Signed-off data-flow diagram and tests-first acceptance matrix. |
| R2 — MVP implementation | Privacy & Memory Center + Studio Job Hub; use existing canonical APIs/stores. | Focused suites pass; no new consent bypass, no outside-workspace writes. |
| R3 — platform acceptance | Windows standard-user UI/upgrade and Android device coverage; supported provider/mock modes. | Full suite green on supported Windows runner; manual/device evidence recorded; no unexplained skips. |
| R4 — v2.8.0 candidate | Bump shared version only after scope freeze; update Android version code, installer metadata, docs/changelog; clean build. | CI, checksums/signature, install/upgrade/rollback acceptance, release note and approval. |

## Out of scope until separately approved

- Implementing all 14 image + 17 video targets, `add_voiceover` or other undocumented route names;
- speculative C1–C9 “Always-On Brain” modules or duplicate orchestration/memory engines;
- background capture, cloud-memory, cloud-vision, notifications or proactive briefing when consent is OFF;
- automatic social posting/message sending;
- migrating, merging, deleting, encrypting or changing retention of the real `.Sonu_AI` vault without policy approval;
- claiming secure erasure, zero-token, fixed latency, always-on or universal-device compatibility without evidence.

## Decision checklist

- [ ] Approve target release number (`2.8.0` proposal) and feature priorities.
- [ ] Approve memory canonical location, export format, retention, encryption and uninstall policy.
- [ ] Approve local vs remote SonuLink threat model and permission wording after v2.7.6 transport findings are closed.
- [ ] Approve Studio Job Hub metadata retention, output workspace and retry/cancel semantics.
- [ ] Confirm Android device/OS matrix and which signed APK is the authoritative distributable.
