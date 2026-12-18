# SonuAI Vision, Project, Chat UI ও Log — Final Audit Plan (বাংলা)

**অডিটের তারিখ:** ১৬ ডিসেম্বর ২০২৬ (UTC)
**পরিধি:** consent-সুরক্ষিত vision capture, Project Studio-তে brief/size routing, chat/status layout, application log খুঁজে পাওয়া ও Windows packaging-এর প্রাসঙ্গিক অংশ।
**অবস্থা:** source-level audit ও regression suite verified; Windows GitHub Actions installer build এবং install/uninstall smoke-test পাস। বাস্তব screen/camera, frozen `mss` capture ও UI visual পরীক্ষা বাকি।

## ১. সারসংক্ষেপ

- Screen এবং camera capture-এর আগে আলাদা consent/capability gate আছে। `vision_click`-এর screenshot path-এ gate-টি সরাসরি পরীক্ষা করে regression test যোগ করা হয়েছে; বাস্তব display/camera ব্যবহার করা হয়নি।
- সংযুক্ত runtime log-এ Gemini 2.5 Flash এবং Flash-Lite vision request নতুন account-এ 404 হয়েছে। Google-এর বর্তমান model docs যাচাই করে vision route-এ Gemini 3.8 Flash primary, 3.6 Flash fallback এবং সমর্থিত 3.x Lite fallback করা হয়েছে; legacy 2.5 ID আর chain-এ যায় না। Live provider call করা হয়নি।
- Project brief-এর `title`, `intro` এবং আলাদা `task` path দেখা হয়েছে। Deep Thinker-এ সর্বশেষ task উচ্চ অগ্রাধিকার পায়—এটি regression test-এ স্পষ্ট করা হয়েছে।
- Video size gate-এ `confirmed`, `clarification_answered` বা `size_confirmed` boolean দিয়ে target ছাড়া build চালানোর ফাঁক বন্ধ করা হয়েছে। আলাদা `task`-এর size/platform-ও পড়া হয়, এবং direct Projects UI build-সহ শেষ shared build boundary-তে fail-closed guard আছে। সাম্প্রতিক task পুরোনো saved aspect ratio-কে override করে।
- Chat header-এ আগে স্থির “Live Duplex” লেখা থাকত, connection offline হলেও। এখন শিরোনামে ছোট connection status এবং তার নিচে microphone/mobile readiness আলাদা লাইনে দেখায়।
- Settings → General & AI-তে **Open logs** control যোগ হয়েছে। এটি user-data log directory খুলে এবং সঠিক local path chat transcript-এ জানায়।
- PyInstaller spec-এ `mss` explicit collection যোগ হয়েছে; Windows Actions-এ onedir build, NSIS install/uninstall ও PE artifact check পাস। তবে installed/frozen app থেকে বাস্তব `mss` screen capture smoke test করা হয়নি।
- Provider নথির ভুল “Gemini quota untouched” নিশ্চয়তা সংশোধন করা হয়েছে। Studio-র primary route OpenRouter/FreeLLMAPI হলেও resilience path এবং native image generation shared Gemini key pool ব্যবহার করতে পারে; runtime routing এই অডিটে বদলানো হয়নি।

## ২. অডিট ফল ও সিদ্ধান্ত

| ক্ষেত্র | পর্যবেক্ষণ | এই পর্যায়ের সিদ্ধান্ত | যাচাই/সীমাবদ্ধতা |
|---|---|---|---|
| Vision consent | `actions/vision_click.py` screenshot-এর আগে `screen_process` যাচাই করে; screen processor screen/camera route-এ consent দেখে; `vision_gesture` camera worker hardware খোলার আগে consent পুনরায় যাচাই করে। `screen_process`-এ screen ও cloud-vision—দুটিই লাগে; camera route-এ camera ও cloud-vision আলাদা। | Fail-closed আচরণ রাখা হয়েছে। `vision_click`-এ consent বন্ধ থাকলে `mss`/hardware পথেও না যাওয়ার regression test যোগ। | Unit test; বাস্তব screen, webcam, permission revocation timing বা provider call করা হয়নি। |
| Vision model availability | সংযুক্ত log-এ `gemini-2.5-flash` ও `gemini-2.5-flash-lite` নতুন account থেকে 404। Google docs অনুযায়ী 2.5 Flash deprecated; 2.5 Flash-Lite access পূর্ব ব্যবহার থাকা account-এ সীমাবদ্ধ। | Vision chain এখন `gemini-3.8-flash` primary, `gemini-3.6-flash` fallback; এরপর image-input-সমর্থিত 3.x Lite models। `api_keys.vision_generate()`-এর সব caller এবং Studio reference-image route-এর model string আপডেট; 2.5 Flash IDs skip করার regression test যোগ। | Official model/deprecation documentation ও unit tests যাচাই; ব্যবহারকারীর API key দিয়ে live image request করা হয়নি, তাই ঐ account-এ runtime success দাবি নয়। সূত্র: [3.8 Flash](https://aistudio.google.com/docs/models/gemini-3.8-flash), [3.6 Flash](https://aistudio.google.com/docs/models/gemini-3.6-flash), [3.5 Flash-Lite](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite), [2.5 deprecations](https://aistudio.google.com/docs/deprecations#gemini-2.5-flash-models)। |
| Project brief 전달 | `projects.py` creation/update path `intro` ও `last_task` সংরক্ষণ করে। `plan_creative_brief_with_thinker()` title, intro, latest task এবং consent থাকলে reference summary prompt-এ দেয়। | Manager payload ও Deep Thinker prompt—দুই স্তরে title/intro/task assertion যোগ। | Provider request mock করা; বাস্তব LLM-এর বিষয়বস্তুর মান যাচাই নয়। |
| Video size/platform gate | `check_pre_project_clarification_needed()`-এর আগের bool bypass-গুলো target text ছাড়াই guard-কে ഒഴിവাতে পারত; intro থাকলে task-only ratio-ও helper-এ না-ও পৌঁছাতে পারত। `start_project_build()` সরাসরি UI থেকে ডাকা যায়। | সব request field থেকে target পড়া; confirmation flag size-এর বিকল্প নয়; manager route ও direct build boundary—দুই জায়গায় gate। পুরোনো project-এর target থাকলে তা ব্যবহার; নতুন task-এ target দিলে task-কে অগ্রাধিকার। | নতুন project, saved video project, direct build, confirmation bypass, task-only size ও ratio override—সবকিছুর unit regression আছে। Render-এর প্রকৃত MP4 dimension hardware/encoder দিয়ে যাচাই হয়নি। |
| Existing video edit | সংযুক্ত source video থাকলে source resolution বজায় রাখার পূর্ব আচরণ ছিল। | Explicit reference video path থাকলে clarification skip হয়; saved project attachment শুধু request-এ edit intent থাকলে target clarification skip করতে পারে—শুধু পুরোনো/generated MP4 থাকলেই নতুন video gate আর bypass হয় না। | Unit test-এ new-vs-edit distinction আছে; বিভিন্ন Windows path/codec ও source resolution-এ manual regression বাকি। |
| Chat/status layout | Status label-এ connection, mic ও mobile তথ্য একসঙ্গে লম্বা হয়ে header title-এর সঙ্গে সংকুচিত হতে পারত; subtitle সবসময় “Live Duplex” বলত। | Header-এ `Connected/Offline/Connecting/Agent Off`; readiness detail দ্বিতীয় লাইনে। | Status-state logic fake widget দিয়ে test; Tkinter নেই বলে বাস্তব layout/render, ছোট resolution, theme বা DPI screenshot পরীক্ষা হয়নি। |
| Application log খোঁজা | `ui._write_log()` transcript/GPU UI queue-তে পাঠায়, durable logger-এ নয়। Durable text log `logger.py`-তে user-data `logs/` folder-এ যায়; `sonu_events.jsonl` আলাদা এবং 5 MB threshold-এ rotate করে 7টি rotated file রাখে। Text log-এর rotation নেই। | Settings-এ **Open logs** button; path transcript-এ দেখানো হয়। User-data directory convention অপরিবর্তিত। | File-manager call mock করা; Windows/macOS/Linux desktop-এ সত্যিকারের folder launch পরীক্ষা হয়নি। Text-log retention এখনো backlog। |
| PyInstaller / `mss` | `mss` requirements-এ ছিল, কিন্তু spec-এর third-party dynamic-collection তালিকায় explicit ছিল না। | Spec-এ `mss` যোগ; Windows CI-তে onedir build, NSIS installer/uninstaller ও PE artifact check চালানো হয়েছে। | Windows Actions build + install/uninstall smoke-test পাস। Installed/frozen executable থেকে `mss` import ও বাস্তব screenshot এখনও যাচাই হয়নি। |
| Provider/quota নথি | Project API hub-এর দাবির সঙ্গে বাস্তব fallback-এর অমিল: text resilience fallback Groq/Gemini pool ব্যবহার করতে পারে; image path native Gemini/Imagen নিতে পারে। | API hub ও image helper-এর docstring বাস্তব আচরণ অনুযায়ী সংশোধন; provider behavior বদলানো হয়নি। | External API call/usage meter যাচাই করা হয়নি। Gemini fallback shared key pool ব্যবহার করতে পারে—এটি release note-এ পরিষ্কার রাখা দরকার। |

## ৩. এই পর্যায়ে যোগ করা code/test পরিবর্তন

- `api_keys.py`, `actions/screen_processor.py`, `actions/vision_click.py`, `core/automation/self_healing_dom.py`, `core/studio/social_agent.py` ও `core/studio/project_api_hub.py` — নতুন account-এর 404-প্রবণ 2.5 vision models বাদ; 3.8 Flash / 3.6 Flash ও supported Lite fallback-এ migration।
- `core/studio/chief_researcher.py` — task/notes/intro/title ও saved context থেকে clarification; bool flag দিয়ে video size skip নয়; attached video edit context রাখা।
- `core/studio/animation_engine.py` — priority-ordered `first_explicit_video_size()` helper।
- `core/studio/media_apk_engine.py` — ভিডিও render-এর target resolution নির্ণয়ে latest task-কে intro/title-এর আগে রাখা; Gemini quota সম্পর্কিত ভুল helper docstring সংশোধন।
- `projects.py` — create/build route এবং `start_project_build()`-এ size gate; clarification হলে UI log/chat-এ প্রশ্ন পাঠানো ও build বন্ধ রাখা।
- `ui.py` — compact connection state + আলাদা readiness line; Settings-এ **Open logs**।
- `sonu_ai.spec` — explicit `mss` collection।
- `core/studio/project_api_hub.py` — provider fallback/quota-isolation সম্পর্কে বাস্তবসম্মত নথি।
- `tests/test_v291_audit_regressions.py` — নতুন targeted tests; `tests/test_v210_studio_and_mobile.py`-তে cloud-vision consent opt-in স্পষ্ট করে brief assertion deterministic করা।

Runtime log attachment শুধু locally পর্যালোচনা করা হয়েছে—repo-তে কপি/commit করা হয়নি; credential বা user data source control-এ যোগ করা হয়নি। `README.md`-এর আগের পরিবর্তন অক্ষত রাখা হয়েছে। সংযুক্ত log-এ সাময়িক phone-pairing/tunnel credential ছিল; নিরাপত্তার জন্য active pairing revoke করে নতুন করে pair করুন।

## ৪. Validation ফল

চালানো হয়েছে:

```text
python -m py_compile <পরিবর্তিত Python source ও test files>   PASS
git diff --check                                             PASS
61 passed, 1 skipped, 1 deselected
Windows Actions: PyInstaller + NSIS build, install/uninstall smoke test, PE artifact check — PASS
```

Targeted tests-এ consent fail-closed, legacy model ID বাদ দিয়ে বর্তমান Gemini vision fallback, Project Manager title/intro/task, video clarification/ratio precedence, direct build guard, chat status model, log-folder path, `mss` spec, privacy tests, logger redaction ও project-media regressions অন্তর্ভুক্ত।

**একটি deselected test-এর কারণ:** `tests/test_v276_project_media_backup_regressions.py::test_live_save_memory_tool_surfaces_backup_failure` `main.py`/Tkinter import করে; এই sandbox Python-এ `tkinter` module নেই। UI logic-এর non-rendering tests minimal Tk stub দিয়ে চালানো হয়েছে, কিন্তু desktop rendering পরীক্ষা সম্ভব হয়নি। **একটি skipped test-এর কারণ:** source checkout-এ optional externally-built `SonuMobile-Companion.apk` নেই; APK থাকলে signature/package structure যাচাই করা হবে। System Python-এ `pytest`-ও ছিল না; test runner ও প্রয়োজনীয় Linux test dependency repository-র ignored `.venv/`-এ ইনস্টল করা হয়েছে—Git source tree-তে নয়.

## ৫. Release-পূর্ব manual audit plan

### ধাপ A — Consent ও hardware (বাস্তব Windows device)

1. Fresh profile-এ screen, camera ও cloud-vision consent বন্ধ রেখে screen question/click এবং camera vision চালান। প্রত্যাশা: কোনো capture/API call নয়; পরিষ্কার consent prompt; cached/private frame থাকলে তা পুনর্ব্যবহার নয়।
2. শুধু screen + cloud-vision চালু করে screen path পরীক্ষা করুন; camera বন্ধ থাকলে camera path যেন এখনও ব্যর্থ হয়।
3. Camera + cloud-vision চালু করে camera analysis পরীক্ষা করুন; screen consent বন্ধ থাকলে screen capture যেন না চলে।
4. চলমান camera stream-এর মাঝখানে consent revoke করে shutdown/loop stop নিশ্চিত করুন। Camera contention বা একাধিক owner-এর আচরণ নথিভুক্ত করুন।
5. Provider-কে পাঠানো image/frame শুধু যথাযথ consent থাকলেই যাচ্ছে—network/mock trace দিয়ে যাচাই করুন; private data log-এ যাচ্ছে কি না দেখুন।

**Pass শর্ত:** consent বন্ধ/অজানা/ব্যর্থ হলে capture ও upload দুটোই বন্ধ; revoke হলে পরবর্তী frame বন্ধ; UI ব্যর্থতা জানায়, app crash করে না।

### ধাপ B — Project brief ও clarification

1. আলাদা title + intro + task দিয়ে image project তৈরি করুন; saved project ও Deep Thinker prompt-এ তিনটিই আছে, এবং latest task priority পায় তা দেখুন।
2. Video request-এ target বাদ দিয়ে new project, saved video project, Projects window “Save & Build” এবং `project_manager` build—সব route পরীক্ষা করুন। প্রত্যেকটিতে 16:9, 9:16, 1:1, 4:5 জিজ্ঞেস করতে হবে; default resolution-এ নীরবে build চলবে না।
3. `confirmed=true`, `clarification_answered=true` বা `size_confirmed=true` পাঠিয়েও target text অনুপস্থিত থাকলে build বন্ধ আছে নিশ্চিত করুন।
4. Intro-তে পুরোনো 9:16 রেখে সর্বশেষ task-এ 16:9 (এবং বিপরীতক্রমে) দিন; clarification ও produced output—দুটিই সর্বশেষ task অনুসরণ করবে।
5. Existing MP4 reference edit করে source resolution বজায় থাকে যাচাই করুন; নতুন video creation-এ পুরোনো unrelated attachment size-এর উত্তর হিসেবে গণ্য হচ্ছে কি না দেখুন।
6. 4টি aspect ratio-র output file metadata/FFprobe দিয়ে মাপুন; advertised resolution ও actual encoded dimensions মিলিয়ে নিন।

**Pass শর্ত:** কোনো fresh video target ছাড়া dispatch নয়; task ও actual renderer একই target বেছে নেয়; edit route source video-র মাপ অকারণে বদলায় না।

### ধাপ C — Chat/status UI

1. Offline, connecting, connected, mic consent off, mic muted, mobile paired/unpaired ও Agent Off—প্রতিটি state-এ header যাচাই করুন।
2. 1000px minimum width, 1280px window, 125%/150% DPI এবং light/dark theme-এ title/status/readiness line ও chips দেখুন।
3. কোনো state-এ “Live Duplex” offline দেখায় না, title/status overlap করে না, এবং microphone/mobile readiness connection status-কে অতিরঞ্জিত করে না নিশ্চিত করুন।

### ধাপ D — Logs ও privacy

1. Settings → General & AI → **Open logs** চাপুন। Windows-এ `%LOCALAPPDATA%\SonuAI\logs`, Linux-এ `~/.local/share/SonuAI/logs`; `SONUAI_DATA_DIR`/portable mode থাকলে সেই override location খুলতে হবে।
2. Transcript-এ দেখানো path, current `sonuai-YYYY-MM-DD_HH-MM-SS.log` এবং `sonu_events.jsonl` মিলিয়ে দেখুন।
3. API key/token redact থাকে এবং user data/credentials Git বা telemetry-তে যায় না যাচাই করুন।
4. দীর্ঘ session চালিয়ে plain text log growth মাপুন; বর্তমানে text log rotation নেই—প্রয়োজন হলে size cap, retention সংখ্যা ও crash-safe rollover-সহ আলাদা change প্রস্তাব করুন।

**Pass শর্ত:** ব্যবহারকারী UI থেকেই folder খুঁজে পান; local path সঠিক; sensitive value log-এ প্রকাশ পায় না।

### ধাপ E — Frozen Windows package

1. ✅ Windows Actions-এ PyInstaller onedir build, NSIS installer/uninstaller ও PE artifact check পাস করেছে; artifact GitHub Actions-এ 14 দিন রাখা হবে।
2. ☐ Installed EXE-তে `actions.vision_click`/`mss` import test, consent-off test এবং explicit consent-on screenshot smoke test করুন।
3. ☐ `%LOCALAPPDATA%`-তে app logs তৈরি ও Settings-এর Open logs button দিয়ে খোলা যায় নিশ্চিত করুন; `Program Files` read-only install-এ user-data path writeable থাকে যাচাই করুন।

**অবশিষ্ট Pass শর্ত:** frozen app-এ `mss` missing error নেই; app settings বন্ধ থাকলে screen capture হয় না; user-data install path writeable। CI installer install/uninstall যাচাই করেছে, কিন্তু screen/camera capture acceptance করেনি।

## ৬. অবশিষ্ট ঝুঁকি ও follow-up

| অগ্রাধিকার | Follow-up | কেন |
|---|---|---|
| P1 | Frozen `mss` import ও consent-on/off screen capture smoke test | Windows CI build/install/uninstall ও PE artifact check পাস; CI-তে frozen screen capture চালানো হয়নি। |
| P1 | বাস্তব screen/camera consent, revocation ও shared-camera test | Unit test hardware lock, driver, permission dialog বা race condition ধরতে পারে না। |
| P1 | UI visual/manual check | Tkinter sandbox-এ নেই; pixel wrapping, DPI, minimum-width overlap যাচাই বাকি। |
| P2 | Plain text log rotation/retention ও structured event coverage নির্ধারণ | Text log এখনো unbounded; structured event log source-এ boot event ছাড়া সীমিতভাবে ব্যবহৃত। |
| P2 | Gemini/Groq Studio fallback-এর user-facing quota/provider policy | নথি এখন সতর্ক, কিন্তু shared Gemini key ব্যবহার runtime-এ বন্ধ/আলাদা করার setting নেই। |
| P2 | `validate_deliverables(expected_domain=...)` domain-specific validation সত্যিই enforce করে কি না আলাদা regression audit | এই task-এর scope-এ validator implementation পরিবর্তন/প্রমাণ করা হয়নি। |
| P3 | Chat transcript persistence প্রত্যাশা স্পষ্ট করা | `ui._write_log()` transcript-এ দেখায়, কিন্তু নিজে durable app log-এ লেখে না; durable system log আলাদা। |

## ৭. চূড়ান্ত গ্রহণযোগ্যতা

- `confirmed` বা `size_confirmed`-এর মতো metadata দিয়ে size/platform gate bypass করা যায় না।
- Consent ছাড়া screen/camera capture বা cloud vision হয় না।
- Title/intro/task Project Studio পর্যন্ত পৌঁছে; newest task-এর precedence tests-এ বজায় থাকে।
- Status headline ও mic/mobile detail আলাদা ও state-সঠিক; Settings থেকে local logs খোলা যায়।
- Windows Actions installer build, install/uninstall smoke test ও PE artifact check পাস; তবে বাস্তব device/GUI এবং frozen `mss` screen/camera smoke test বাকি। তাই audit-টি **source + targeted tests + Windows installer CI verified**, কিন্তু **hardware/package capture/UI visually verified নয়** বলে চিহ্নিত করতে হবে।
