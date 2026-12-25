# SonuAI V2.7.6 — Hardware-Optimized Hybrid Architecture Plan

**তারিখ:** 2026-12-16  
**নীতি:** `Zero Local LLM / Zero Offline TTS` অপরিবর্তনীয়  
**উদ্দেশ্য:** বিদ্যমান SonuAI architecture পুনর্ব্যবহার করে RAM, CPU, GPU/VRAM-কে local perception, deterministic processing ও authorized automation-এ কার্যকরভাবে ব্যবহার করা; cloud language model ও voice provider-কে স্পষ্টভাবে cloud হিসেবে চিহ্নিত রাখা।

---

## 1. স্থির নীতি ও সৎ সীমা

1. **Local LLM যোগ হবে না।** Local text generation, reasoning model, Ollama, llama.cpp, Transformers-ভিত্তিক generator বা সমতুল্য local language model এই পরিকল্পনার বাইরে। বিদ্যমান zero-local-LLM tests বজায় থাকবে।
2. **Offline TTS যোগ হবে না।** Piper, pyttsx3, Coqui বা অন্য local speech synthesizer যুক্ত হবে না। Voice synthesis-এর জন্য অনুমোদিত provider path-ই থাকবে।
3. **Local ONNX perception অনুমোদিত।** Object/face detection, OCR, segmentation, image preprocessing, wake-word detection ও deterministic rules—এসব LLM/TTS নয়; প্রয়োজন ও consent অনুযায়ী CPU বা GPU-তে চালানো যাবে।
4. **Hardware ব্যবহার মানে hardware-কে সবসময় 100% চাপ দেওয়া নয়।** উপলভ্য RAM/CPU/GPU/VRAM detect করে কাজ অনুযায়ী ব্যবহার, সীমা মানা ও CPU fallback দিতে হবে। Background capture বা continuous inference চালু করার অনুমতি এটি নয়।
5. **Permission আলাদা থাকবে।** App `Active` হলেই microphone, camera, screen capture, cloud vision, cloud memory বা notifications অনুমোদিত হবে না। প্রত্যেক control-এর বর্তমান consent gate মানতে হবে।
6. **একটি owner, একটি state source।** `main.py`/`core/session`, `agent/`, `memory/`, `vision/`, `core/vision/`, `core/device/` ও `core/mobile/`-এর existing দায়িত্ব পুনর্ব্যবহার করতে হবে। Duplicate brain, router, camera manager, persistent memory store বা mobile bridge নয়।
7. **`.Sonu_AI` vault অক্ষত থাকবে।** এই plan থেকে কোনো vault migration, merge, cleanup, retention/GC change বা deletion অনুমোদিত নয়। নতুন test হলে isolated temporary data ব্যবহার করতে হবে।

> এই নীতিতে SonuAI হবে **hardware-accelerated local perception + local tools/memory + remote language/voice provider**-সহ hybrid assistant। এটি পুরোপুরি offline conversational assistant হবে না: network/provider অনুপস্থিত হলে full language generation ও provider voice synthesis পাওয়া যাবে না।

---

## 2. বর্তমান checkout-এর inventory

| ক্ষেত্র | এখনকার ভিত্তি | অবস্থান/সীমা |
|---|---|---|
| Local vision/perception | ONNX object/face models, OCR, segmentation, image enhancement, recording ও vision events/pipeline আছে। | `vision/`, `models/`, `core/vision/`, `core/device/`; modules বিদ্যমান, কিন্তু সব live assistant vision flow একই pipeline দিয়ে চলে—এমন end-to-end প্রমাণ নেই। |
| GPU/CPU selection | ONNX Runtime provider-chain ও hardware detection আছে; vision runtime CPU fallback দিতে পারে। | `core/device/hardware.py`, `core/device/gpu_compute.py`, `vision/runtime.py`; বর্তমান owners-কে extend করতে হবে, দ্বিতীয় inference owner নয়। |
| Wake word | Local ONNX wake-word path আছে; এটি speech-to-text বা TTS নয়। | `actions/wake_word.py`, `actions/sonuai_wake.py`; microphone consent অক্ষুণ্ণ রাখতে হবে। |
| Agent/tools | Planner, executor, loop guard/resilience, session FSM ও task supervisor আছে। | `agent/`, `main.py`, `core/session/`, `core/automation/`; tool execution স্থানীয় থাকবে এবং প্রয়োজনমতো confirmation নেবে। |
| Persistent memory | JSON memory, scoped preferences, SQLite/FTS lifelong memory, local recall fallback ও explicit forget/clear surfaces আছে। | `memory/memory_manager.py`, `memory/lifelong_engine.py`; optional cloud embedding/extraction-কে local operation বলে ধরা যাবে না। |
| Provider routing | Google default; user setting/key থাকলে Groq agent-text/plan route; Gemini key rotation/model fallback ও basic call/token counters আছে। | `providers.py`, `api_keys.py`; per-task/per-session budget ও complete multi-provider cost router নয়, তবে শূন্য থেকে নতুন router বানানোর প্রয়োজন নেই। Studio-এর `core/studio/token_optimizer.py` আলাদা product-token budgeting করে। |
| Consent/security | Mic/screen/camera/cloud vision/cloud memory-সহ আলাদা privacy controls; keyring, logging redaction ও safe HTTP modules আছে। | `core/privacy/`, `core/security/`; প্রতিটি integration-এ এগুলো বজায় রাখতে হবে। |
| Local LLM / Offline TTS | Production tree-এ intentionally অনুপস্থিত; tests সরাসরি নিষিদ্ধ import পরীক্ষা করে। | `tests/test_v199_universal_master_agents.py`, `tests/test_v254_mobile_redesign_studio_agents_and_lightweight.py`, `core/studio/universal_polyglot_engine.py`; এই plan এগুলো বদলায় না। |

---

## 3. সংশোধিত 3-D architecture

```text
                    USER INPUT / USER-STARTED TASK
                                │
                  Session + consent/policy checks
                    main.py / core/session / privacy
                                │
              ┌─────────────────┴─────────────────┐
              │                                   │
   Text / planning / voice              Screen / camera input
              │                                   │
 Local deterministic routing            Explicit source consent
   (CPU; no generative model)             screen_feed / camera_broker
              │                                   │
 Existing provider route                 Existing vision pipeline
 Google default; optional Groq            ONNX: detect / OCR / segment
              │                                   │
 Remote language/voice output         Auto GPU (CUDA/DirectML) → CPU
              │                                   │
              └───────────────┬───────────────────┘
                              │
               Local tool executor + result verification
                     agent/executor + existing actions
                              │
               Existing memory owner, if allowed/needed
                  memory_manager / lifelong_engine
```

### Dimension 1 — Hardware-accelerated local perception & deterministic work

**ব্যবহার:** ONNX vision inference, OCR, face/object detection, segmentation, image preprocessing, wake-word detection এবং exact-rule classification। এই dimension-এ generative local language model থাকবে না।

**কাজ:**

- Existing `vision/`, `core/vision/`, `core/device/` modules-এর owner map ও live call paths নথিভুক্ত করুন। `VisionPipeline`/vision action-এর কোনটি কোন capture source ব্যবহার করে তা পরীক্ষা করুন।
- `core/device/hardware.py`-এর provider-chain/CPU fallback এবং `vision/runtime.py`-এর selection ব্যবহার করুন; `core/local_engine/` নামে existing vision code কপি করে parallel stack বানাবেন না।
- প্রতিটি active vision module-এর readiness/status নির্ভরযোগ্য করুন: `disabled`, `waiting_permission`, `model_missing`, `ready`, `degraded`, `error`; inference failure-এ UI/session ভাঙবে না।
- ONNX session lazy-load/reuse করুন; একই model বারবার load না করে বর্তমান model manager/owner-এ lifecycle রাখুন। একসঙ্গে কত inference চলবে তা RAM/VRAM ও thermal state অনুযায়ী bounded হবে।
- Capture OFF, permission revoked, source stale, model missing বা GPU unavailable—প্রতিটি অবস্থার fallback আলাদা করে পরীক্ষা করুন।

### Dimension 2 — Memory, working context ও safe cache

Persistent user memory হবে **শুধু existing `memory/` owner**। Cache ও memory-কে একই জিনিস ধরে নতুন database বানাবেন না।

| Tier | উদ্দেশ্য | প্রস্তাবিত নিয়ম |
|---|---|---|
| 1. Working context | চলতি session-এর সাম্প্রতিক message/tool context | RAM-এ bounded ও session-scoped; session শেষ/clear হলে policy অনুযায়ী বাদ। |
| 2. Vision result cache | একই consented source/frame-এর local detections/OCR-এর duplicate কাজ কমানো | In-memory, ছোট TTL, size cap; key-তে source, frame signature, resolution/preprocess, model version ও permission state অন্তর্ভুক্ত। Raw frame স্থায়ীভাবে cache নয়। |
| 3. Preference/fact memory | User-approved long-term preferences/facts | বিদ্যমান `memory_manager.py`/`lifelong_engine.py`; scope, inspect/forget/clear ও vault boundary বজায় থাকবে। |
| 4. Provider response cache | নিরাপদ, deterministic, read-only পুনরাবৃত্ত কাজ | Query একা key নয়: context/model/prompt/version/locale/policy যোগ করতে হবে। Tool side-effect, personal answer, current status বা permission-sensitive response default-এ cache নয়। |

**Cache flow:** consent/policy → current context → eligible cache lookup → local deterministic/perception processing → প্রযোজ্য হলে provider call → যাচাই → কেবল eligible result cache। Cache hit কখনো বর্তমান permission check bypass করতে পারবে না।

### Dimension 3 — Capability-based remote API router

নতুন `core/api_router/` duplicate implementation-এর বদলে `providers.py`-কে একমাত্র provider decision entry point হিসেবে ধাপে ধাপে উন্নত করুন; `api_keys.py`-এর key rotation/fallback ও `core/security/keyring.py` পুনর্ব্যবহার করুন।

| Route | কোথায় চলে | কখন ব্যবহার হবে |
|---|---|---|
| Local deterministic | CPU | Exact command parsing, fixed rules, status/validation, simple work যা generative reasoning চায় না। |
| Short text/classification | Configured Google Flash-Lite class | Local rules যথেষ্ট না হলে; provider/model ID বর্তমান catalog-এ যাচাই করে। |
| General chat/planning | Configured Google Flash class | ভাষা-উৎপাদন দরকার হলে; এটি remote inference। |
| Optional complex agent text | User-enabled Groq route | শুধু key/configured opt-in থাকলে; Groq-hosted model-ও remote, local brain নয়। |
| Vision/multimodal | Local ONNX first; optional remote Gemini vision | Local detections/text যথেষ্ট না হলে **Cloud Vision consent** থাকলেই image/frame provider-এ পাঠানো যাবে। |

Plan-এর “API-3 Llama” নাম ও `openai/gpt-oss-120b` model ID একে অন্যের সঙ্গে মেলে না; API-2 ও API-4-এ একই Gemini model থাকলে সেগুলোকে চারটি পৃথক API বলা যাবে না। Routing-কে **capability/workload** দিয়ে বর্ণনা করুন, provider count দিয়ে নয়। কোনো model ID hardcode করার আগে বর্তমান provider catalog ও API response পরীক্ষা করুন।

**ব্যয়/usage:** provider-প্রদত্ত token usage, estimated usage এবং local CPU/GPU resource পৃথকভাবে log করুন। Local vision-এর জন্য provider token কমতে পারে, কিন্তু 60–70% savings বা “zero cost” benchmark ছাড়া দাবি করা যাবে না। API key কখনো source/config example-এ plaintext-এ commit নয়।

---

## 4. Hardware resource policy

Hardware auto-detect হবে, কিন্তু task/permission অনুযায়ী কাজ করবে; একটি provider-এর ব্যর্থতায় পুরো assistant বন্ধ হবে না।

| Resource | ব্যবহার | Guardrail |
|---|---|---|
| RAM | Loaded ONNX sessions, bounded working context, short-lived event/cache buffers | Lazy load, reuse, size cap, idle unload/cleanup; raw screen/camera frames দীর্ঘমেয়াদি RAM cache নয়। |
| CPU | Deterministic routing, OCR/vision CPU fallback, I/O ও lightweight background work | Thread/concurrency cap, background priority, bounded queue; UI/audio responsiveness নষ্ট করা যাবে না। |
| GPU/VRAM | অনুমোদিত local ONNX vision, segmentation/image processing এবং compatible video/image operations | `core/device/hardware.py` provider chain; CUDA/DirectML থাকলে ব্যবহার, VRAM pressure/error হলে CPU fallback; GPU না থাকলেও feature graceful থাকবে। |
| Disk/model assets | বর্তমান অনুমোদিত ONNX/assets | Model auto-download নয়; licensing, provenance, checksum, package impact ও user consent আগে যাচাই। Models Git-এ অকারণে বড় binary হিসেবে যোগ নয়। |

### Runtime profiles

- **Auto (default):** উপলভ্য hardware detect; task অনুযায়ী GPU বা CPU বেছে নেয়; capture/inference কেবল consented active request-এ।
- **Balanced:** UI/audio responsiveness আগে; bounded vision concurrency ও cache।
- **Performance:** GPU/VRAM থাকলে consented vision workload দ্রুত করে; thermal/VRAM pressure-এ degrade করে।
- **Low-power:** background workload কম/বন্ধ, lower capture rate/resolution এবং model unload।

Profile-এর FPS, thread count, RAM/VRAM ceiling hardware benchmark-এর আগে hardcode নয়; runtime-এ available memory/temperature/provider capability অনুযায়ী clamp করতে হবে। Cloud Gemini/Groq-এর generation local GPU-তে চলে না; local GPU কেবল SonuAI-র local workload-এ কাজ করবে।

---

## 5. 24/7 readiness — নিরাপদ সংজ্ঞা

**২৪/৭ ready** মানে user explicitly enable করলে process/tray/service চালু থাকতে পারে, request এলে কাজ শুরু করে, আর idle অবস্থায় resource কমায়। এর অর্থ নয়: সবসময় LLM call, continuous screen/camera/mic capture, auto-notification বা user stop অমান্য করা। বিদ্যুৎ বন্ধ, sleep, OS update, hardware failure বা network/provider outage-এ uptime নিশ্চিত করা যায় না।

### Reuse ও hardening

1. `core/session/lifecycle.py`, `core/session/fsm.py`, `main.py` ও `core/automation/task_supervisor.py`-এর lifecycle একত্রে map করুন; দ্বিতীয় watchdog/heartbeat/thread owner নয়।
2. First-run/start-at-login default-কে explicit user choice-এর সঙ্গে মেলান; `agent_active` কখনো sensor permission হিসেবে ব্যবহার হবে না। Existing code path-এর default/Windows autostart behavior acceptance-এ যাচাই করুন।
3. Single-instance guard, bounded queue, cancel/timeout, duplicate action prevention, exponential backoff, health/status এবং crash recovery পরীক্ষা করুন।
4. Windows sleep/wake, network loss, provider quota, GPU unplug/driver reset, model missing, repeated restart ও graceful stop/start test করুন।
5. Idle অবস্থায় capture OFF; user stop/exit সর্বদা কার্যকর। Restart-এর পর explicit mic/screen/camera/cloud settings ছাড়া নতুন permission চালু নয়।

---

## 6. Implementation phases & exit gates

### Phase 0 — Contract ও baseline

- Zero Local LLM/Zero Offline TTS tests ও docs immutable guard হিসেবে রাখুন।
- `providers.py`, `api_keys.py`, `core/security/keyring.py`, agent/session, memory, vision ও hardware provider chain-এর owner/data-flow map তৈরি করুন।
- Current model IDs, packaged ONNX assets, license/provenance, CPU/GPU behavior ও existing app size record করুন।
- **Exit gate:** duplicate owner নেই; কোন input local হবে/কোনটি remote হবে এবং কোন consent লাগবে—স্পষ্ট।

### Phase 1 — Hardware-aware local perception

- Existing vision pipeline/camera broker/screen feed call paths যাচাই ও একক owner-এ integrate করুন।
- Model readiness, timing, active provider, RAM/VRAM estimate, error/fallback status surface করুন।
- GPU → CPU fallback ও model session reuse/lazy load test করুন।
- **Exit gate:** consent OFF হলে capture/inference নেই; GPU না থাকলে CPU fallback; model missing-এ UI/session crash নয়।

### Phase 2 — Safe memory/cache

- Session context, ephemeral vision cache ও existing persistent memory-এর পৃথক lifecycle লিখুন।
- Cache key, TTL, size cap, invalidation, permission check, restart behavior ও stale result handling implement/test করুন।
- **Exit gate:** cache hit কখনো stale/personal/side-effect result ফেরায় না; forget/clear এবং `.Sonu_AI` protection অক্ষুণ্ণ।

### Phase 3 — Existing provider router ও cost/usage

- Existing route-কে capability tags/usage metadata দিয়ে পরিষ্কার করুন; remote fallback policy provider ও consent অনুযায়ী নির্ধারণ করুন।
- API-1/2/3/4-কে provider brand নয়, workload route হিসেবে test করুন; model IDs current catalog-এ validate করুন।
- 429, invalid key, timeout, provider unavailable, cloud vision OFF, zero keys ও network unavailable cases test করুন।
- **Exit gate:** remote call path user-visible/consented; secrets keyring-এ; usage report actual বনাম estimated আলাদা দেখায়।

### Phase 4 — 24/7 resilience ও hardware tuning

- Repeated start/stop, sleep/wake, crash, network switch, session reconnect, queued work, idle resource use ও user-stop tests।
- CPU-only, CUDA/DirectML, VRAM pressure ও thermal throttle-এ benchmark।
- **Exit gate:** process recovery হয়, duplicate action/thread নেই, permissions reset/override হয় না, idle resource usage measured।

### Phase 5 — Packaging & honest release claims

- Optional ONNX/runtime libraries-এর installer size, DLL compatibility, license, startup cost ও native fallback মাপুন।
- নতুন model weights auto-download বা installer-এ যোগ করার আগে separate approval; no new cloud key in repository. Build artifact exact source commit-এ test করুন।
- Token, FPS, latency, quality, RAM/VRAM ও package-size claims শুধু measured report-সহ publish করুন।

---

## 7. Acceptance test matrix

| Area | Pass criteria |
|---|---|
| Policy | Production source-এ local LLM/offline TTS import/model loader নেই; current zero-local tests pass। |
| Privacy | Mic/camera/screen/cloud-vision/cloud-memory OFF হলে সংশ্লিষ্ট capture/upload হয় না; revoke race ও stale queue blocked। |
| Hardware | Auto picks available ONNX provider; GPU/VRAM failureে bounded CPU fallback; model unavailableে clear degraded state। |
| Memory/cache | Scoped memory leak নেই; cache key/invalidation/context/TTL correct; explicit forget/clear obeyed; vault untouched। |
| Provider routing | Google default, Groq only with explicit configuration, vision only with cloud-vision permission; no keys/network graceful behavior। |
| 24/7 | Explicit start-at-login, user stop, idle mode, sleep/wake, crash/restart, network recovery, single-instance ও duplicate-action tests pass। |
| Cost/performance | Baseline-vs-after test logs provider tokens, local CPU/GPU time, peak RAM/VRAM, latency, frames/sec ও app startup separately। |
| Packaging | Supported Windows GPU/no-GPU paths, clean install/update smoke, native dependencies and exact artifact size/hash checked। |

---

## 8. এই plan-এ নিষিদ্ধ/ভুল shortcut

- `core/brain/`, `core/api_router/`, `core/local_engine/` বা `memory/cache/` পূর্ণ parallel subsystem বানিয়ে existing owners duplicate করা।
- Local LLM, offline TTS বা hidden model download যোগ করে zero-local policy ভাঙা।
- Gemini/Groq cloud inference-কে local inference বা local GPU-তে চলা কাজ বলে উপস্থাপন করা।
- User capture/cloud consent ছাড়া frame, memory excerpt বা audio provider-এ পাঠানো।
- Persistent cache-এ raw screen/camera image জমা করা; plain query-only cache; tool action result reuse করা।
- API secret `providers.json`/`api_keys.json`-এ plaintext রাখা বা source control-এ commit করা; existing keyring bypass করা।
- Hardware resource “সবসময় ব্যবহার” মানে CPU/GPU full load, continuous capture বা unlimited cache ধরা।
- `.Sonu_AI` vault-এ migration, merge, cleanup, GC/retention change বা deletion করা।
- Measured evidence ছাড়া 60–70% token savings, fixed FPS/latency, zero-cost বা “সবসময় কাজ করবে” claim করা।

---

## 9. এই implementation pass-এর পরিবর্তন ও খোলা gate

বর্তমান working tree-তে existing owner-গুলো extend করা হয়েছে; parallel brain/router/database বা model-download path যোগ করা হয়নি:

- `core/device/hardware.py`-এর `create_ort_session` এখন detector-এর explicit CPU/DirectML/CUDA preference নেয়; unavailable বা failed GPU path CPU-তে degrade করে। `vision/object_detector.py` একই session owner পুনর্ব্যবহার করে এবং active execution provider/status জানায়।
- `vision/runtime.py` bounded runtime limits, best-effort CPU/RAM/ONNX/GPU ও NVIDIA VRAM snapshot, opt-in hardware profile recommendation এবং thread-safe rolling FPS/latency meter দেয়। এগুলো hardware benchmark নয়; FPS values scheduler cap, measured throughput claim নয়।
- `vision/camera_manager.py` camera opt-in না থাকলে capture শুরু করে না, running capture-এ consent revoke হলে frame clear করে stop করে; packet source explicit। `vision/vision_pipeline.py` source consent/staleness recheck, bounded FPS/detection pacing, status/error reporting ও short-TTL in-memory event cache যোগ করে। Raw frame pipeline-এ ধরে রাখা বা cache করা হয় না; cached events consent recheck ছাড়া ফেরে না।
- `api_keys.py`/`providers.py` Google/Groq success usage actual বনাম estimated tokens, provider, model, workload এবং UTC daily aggregate-এ record করে; prompt, response text, key বা image content stats-এ লেখা হয় না। Counter RAM-এ থাকে এবং restart-এ reset হয়। UI-এর existing aggregate call/token surface-ই ব্যবহার হয়।

**Validation snapshot (local headless):** targeted hardware/runtime/provider/privacy tests **83 passed**; eight user-reserved Tk/display/APK checks চালানো হয়নি। Zero Local LLM / Zero Offline TTS guard test চলেছে এবং pass করেছে। Local Windows installer/Android SDK নেই।

**সীমা:** generic `VisionPipeline` এখনো `main.py`-এর live Gemini screen-feed-এ local-first replacement নয়; live cloud frame path আগের capture/cloud consent policy-তেই চলে। Existing camera action-এর local YOLO path আছে, কিন্তু পুরো live flow-এর local-first token/performance measurement হয়নি। কোনো FPS/token savings/uptime benchmark দাবি করা হচ্ছে না। Build artifact কেবল নতুন exact source commit-এ Actions সফল হলে fresh বলা হবে; Android companion-কে PC assistant-এর offline Android port বলা যাবে না।

## সিদ্ধান্ত

এই প্রকল্পে CPU/RAM/GPU/VRAM-এর সর্বোত্তম ব্যবহার হবে **local perception ও deterministic processing-এ**; language generation ও TTS provider-backed থাকবে। সঠিক পরবর্তী কাজ হলো নতুন brain/router/database লেখা নয়—প্রথমে current owners map করা, তারপর resource-aware ONNX/vision integration, bounded consent-aware cache, provider usage/fallback reporting এবং 24/7 lifecycle acceptance উন্নত করা।
