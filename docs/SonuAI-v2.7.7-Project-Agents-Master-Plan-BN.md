# SonuAI v2.7.7 — Goal-কেন্দ্রিক Project Agent Master Plan

- **অবস্থা:** v2.7.7 Phase 1–6-এর source/test slices সম্পন্ন; Phase 4 optimizer post-change re-verification এখন evidence-ভিত্তিকভাবে বন্ধ (আলাদা measurement evidence ছাড়া verified নয়)। বাকি রয়েছে কেবল current-head CI, main থেকে release publication, এবং hardware/device/GPU/provider/manual visual acceptance — এগুলো headless test দিয়ে পূরণ করা যায় না বলে আলাদা gate হিসেবে চিহ্নিত।
- **প্রস্তুতির তারিখ:** 2026-12-16

### Implementation progress (2026-12-16 source + test audit)

- **v2.7.6 complete:** PR #5 `main`-এ merge হয়েছে; `v2.7.6` release-এ main commit `a004d395d1cb72a79860879e0e360f83a32e11a5` থেকে Windows installer এবং debug-signed SonuMobile validation APK প্রকাশিত।
- **Phase 1/P0 implemented slice:** public page-wise PDF extraction, local attachment inventory/chunk retrieval, page/source-aware Chief Researcher citation checks, revisioned Charter + Bengali blueprint PDF, separate generated-attachment manifest, user approval gate এবং default-OFF `cloud_project_documents` consent/UI notice source ও tests-এ আছে। Scanned/no-text PDF-তে OCR/cloud fallback শুরু হয় না।
- **Phase 2/P0 implemented slice:** versioned domain roster, project-local persistent ledger, approved goal changes, typed handoff, role/path/symlink guards এবং OS-backed cross-process write/ledger locks যোগ হয়েছে। একই file lease ও concurrent ledger update-এর multiprocessing tests আছে।
- **Phase 3/P1 implemented slice:** Project detail view-তে Charter/goal/status/evidence; safe stage-boundary pause, checkpoint resume এবং cancel control আছে। Resume saved project stage ও manifest revalidate করে; non-code acceptance resume কেবল in-workspace manifest-verified artifact গ্রহণ করে। In-flight stage শেষ হতে পারে—pause instant process suspension নয়।
- **Phase 4/P1 implemented slice:** Planner/Coder/Builder/Reviewer/Fixer/Reporter approved Charter/task-contract context পায়; deliverable/acceptance criteria contract ID-তে pinned; Builder/Reviewer evidence gate ও Fixer path scope বজায় আছে। Code Optimizer এখন explicit optimization request-এ conditional stage; labeled metric, measured value, inert method, workspace-contained evidence ও SHA-256 validation ছাড়া provider call হয় না। Optimizer source read-only proposal report দেয়; downstream code edit-এর পরে project-এর `performance_remeasurement` evidence (আলাদা workspace file, একই metric, post-change value, SHA-256-সহ) যাচাই হলেই final acceptance-এ `post_change_metric_verified` হয় — SonuAI নিজে declared Method চালায় না; baseline evidence বদলে গেলে বা measurement উন্নতি না দেখালে pending-ই থাকে।
- **Phase 5/6:** current 8 image + 7 video wrapper routes এখন deterministic local/mock success tests পায়; test inputs-এর source-image/video hashes অপরিবর্তিত থাকে, কিন্তু fake FFmpeg/provider/model output actual mux, visual quality বা hardware success প্রমাণ করে না। Office route-এ XLSX formula/PPTX layout/PDF extractability-এর local checks আছে, কিন্তু সব format-এর Bengali layout/renderer acceptance নেই। Device/GPU/provider/media matrix ও human visual/render review বাকি, তাই Office/Image/Video-কে universal shipped/complete বলা যাবে না। 3D map এখন `SonuAI_v2.7.7_Draft_Full_3D_Architecture.html`-এ current Charter/governance/optimizer/lifecycle source paths দেখায়; এটি runtime, domain বা device acceptance নয়। পুরোনো v2.7.6 path compatibility redirect হিসেবে রাখা হয়েছে। Real-FFmpeg acceptance (`tests/test_v277_media_real_ffmpeg.py`) এখন আসল binary দিয়ে trim+merge চালিয়ে OpenCV decode ও source-hash অপরিবর্তিত থাকা যাচাই করে; FFmpeg-বিহীন পরিবেশে test skip হয়।
- **Validation on this workspace state:** Full local Linux suite on the v2.7.7 completion head — 907 passed + 1 isolated reconnect test passed separately, 9 skipped, 1 existing `mss.mss` deprecation warning, 2 subtests passed. `git diff --check` clean. Local tests do not replace modified-head CI or manual Windows/Android/device/provider/GPU/render acceptance.
- **Release/build workflow hardening:** Windows/Android build artifacts source version থেকে নাম পায়; `main` push এবং pull-request build দুটোই current commit/PR head থেকে onedir installer বা APK artifact তৈরি করে; build jobs read-only, artifact upload বাধ্যতামূলক, আর contents-write কেবল guarded `workflow_dispatch` release job-এ। Release job current `main` HEAD ও version-tag target পুনরায় যাচাই করে। Full Python regression suite আলাদা Linux workflow-তে cross-platform dependency file, OpenCV/audio native libraries ও capped thread settings-সহ চলে; reconnect integration node isolated, hard-timeout-সহ। Windows job installer build/install/uninstall acceptance-এ থাকে। তিনটি workflow-এর YAML syntax PyYAML দিয়ে parse হয়েছে। Head `2d786c1`-এ Android debug validation passed ও publisher skipped; Linux regression job broad-suite step-এ exit code 2-তে failed, isolated reconnect step চলে নি; Windows installer build চলমান। Linux failure diagnostics পরের run-এ যাচাই করা হবে, তাই current-head acceptance ও release gate খোলা আছে। PR #8 head (`f0786b2` + optimizer/media completion) local validation সম্পন্ন; current-head CI পাসের পরেই PR merge এবং `workflow_dispatch` দিয়ে main থেকে v2.7.7 tag/release publication হবে — তার আগে release claim নয়।
- **Version decision:** ব্যবহারকারী updated artifacts-এর জন্য v2.7.7 অনুমোদন করেছেন; shared source থেকে Android versionCode হবে 20707। এটি production-release approval নয়—current-head CI এবং device/manual acceptance আলাদা gate থাকবে।

> Section 2-এর “বর্তমান checkout baseline” হলো initial plan লেখার সময়ের source snapshot; implementation progress ও test evidence-এর বর্তমান অবস্থা এই অংশে হালনাগাদ করা হয়।
- **লক্ষ্য:** Project section-কে স্থায়ী পরিচয়, নিজস্ব mission/goal, project-scoped memory এবং কঠোর কাজের সীমানাসহ একটি নিরাপদ multi-agent workspace-এ উন্নীত করা।
- **কেন্দ্রীয় ফোকাস:** Chief Researcher project title, introduction ও সংযুক্ত blueprint PDF বিশ্লেষণ করে source-cited Charter এবং attached blueprint PDF তৈরি করবে; প্রতিটি specialist agent নিজস্ব goal অনুযায়ী কাজ করবে এবং অন্য agent-এর মালিকানাধীন কাজে অননুমোদিত হস্তক্ষেপ করবে না।

> **সীমা:** “জীবন্ত মানুষের মতো” বলতে এখানে ধারাবাহিক পরিচয়, একই project-এ আগের সিদ্ধান্ত মনে রাখা, নিজস্ব লক্ষ্য অনুযায়ী পরবর্তী পদক্ষেপ প্রস্তাব এবং অগ্রগতি জানানো বোঝানো হয়েছে। SonuAI-র agent-কে সচেতন/মানুষ বলে দাবি করা হবে না। তাদের autonomy থাকবে কেবল user-approved project, tool permission এবং নির্দিষ্ট file/artifact scope-এর মধ্যে।

---

## 1. Executive decision — v2.7.7-এ কী বদলাবে

v2.7.7-এর মূল পরিবর্তন হবে **task-triggered role থেকে goal-driven project member-এ রূপান্তর**। Agent-এর পরিচয় কোনো এককালীন নির্দেশ—যেমন “একটি file বানাও”—নয়; বরং project চলাকালে তার স্থায়ী mission থাকবে। সে প্রয়োজনীয় ছোট কাজ নিজেই সাজাতে পারবে, কিন্তু অন্য agent-এর goal, owned file বা অনুমতি নিজের মতো বদলাতে পারবে না।

### v2.7.7-এর পাঁচটি প্রধান সিদ্ধান্ত

1. **Chief Researcher হবে project kickoff-এর নথি-ভিত্তিক charter owner।** User-এর মূল title/intro এবং attached PDF blueprint পড়বে; source-page citation-সহ project goal, scope, deliverables ও acceptance criteria প্রস্তাব করবে। User অনুমোদন না করা পর্যন্ত project team-কে production কাজ শুরু করতে হবে না।
2. **প্রতিটি project agent-এর স্থায়ী profile ও goal থাকবে।** Goal স্থায়ী; agent-এর ভেতরের subtask প্রয়োজনমতো বদলাবে। Project বন্ধ/পজ/রিজিউম করলেও agent-এর project-scoped progress ও আগের সিদ্ধান্ত থাকবে।
3. **Non-interference prompt দিয়ে নয়, code permission দিয়ে enforce হবে।** Agent registry, workspace path guard, artifact ownership, write lease এবং handoff contract ছাড়া কোনো role অন্য role-এর file বা state পরিবর্তন করতে পারবে না।
4. **Code, Office, Image ও Video—প্রতিটি domain-এ কেবল দরকারি specialist সক্রিয় হবে।** সব agent-কে একসঙ্গে চালানো, সব অনুরোধকে code project ধরা, বা provider/GPU route আছে বলে output নিশ্চিত বলা হবে না।
5. **v2.7.6-এর design document-কে implementation-এর প্রমাণ ধরা হবে না।** Current checkout, CI এবং বাস্তব acceptance-ই truth source। পুরোনো document-এর unsupported সংখ্যা, token-saving percentage, fixed audio chunk বা “সম্পূর্ণ wired” claim পুনরায় যাচাই ছাড়া v2.7.7-এ যাবে না।

### কী v2.7.7-এর লক্ষ্য নয়

- `main.py`-এর live voice/chat বা `agent/planner.py`-এর সাধারণ task flow-কে এক ধাপে নতুন universal supervisor দিয়ে প্রতিস্থাপন নয়।
- সব domain-এর code একসঙ্গে বড় rewrite নয়; compatibility facade ও ছোট vertical slice রেখে ধাপে ধাপে migration।
- permission ছাড়া file-এর বাইরে write, dependency install, shell command, social publish, camera/screen capture বা cloud-এ attachment পাঠানো নয়।
- “সব agent সব project-এ সক্রিয়”, “সব build pass”, “সর্বোচ্চ quality”, বা “০ token” ধরনের প্রমাণহীন guarantee নয়।

---

## 2. Current source baseline ও সংযুক্ত document-এর সঙ্গে reconciliation

নিচের অবস্থা current workspace source দেখে লেখা। Attachment-গুলো মূল্যবান design proposal; কিন্তু সেগুলোর প্রতিটি পুরোনো current-state দাবি বা target সংখ্যা বর্তমান source-এর সঙ্গে মেলে—এমন ধরে নেওয়া যাবে না।

| ক্ষেত্র | বর্তমান checkout-এ দেখা অবস্থা | v2.7.7 সিদ্ধান্ত |
|---|---|---|
| Project execution/state | `projects.py`-এর `ProjectRunner` production build path-এ serial `_AGENTS_SIX` চালায়: Planner → Coder → Builder → Reviewer → Fixer → Reporter। `projects.json`-এ project-level `completed_steps`, `pending_step`, `checkpoint_updated_at` ও run status রাখা হয়; কিন্তু per-agent stable profile, goal version, owned scope বা project-scoped continuity memory দেখা যায়নি। | ছয়টি stage-কে versioned goal profile-এ map করে বর্তমান project checkpoint-গুলোর সঙ্গে compatible migration; existing `ProjectRunner` API/tests বজায় রাখা। |
| Chief Researcher | `core/studio/chief_researcher.py` title ও brief থেকে single LLM response-এর blueprint/master prompt বানায়, `sonuai_demo_blueprint.png`, `.md` dossier/master prompt ও JSON workspace-এ লেখে। `ProjectRunner`-এ call শুধু code pipeline-এ, default transport বা `force_chief_research` হলে; non-code route তার আগে return করে। Function-এ default 62s pacing থাকলেও তা একা 60–90s গভীর গবেষণা বা source validation-এর প্রমাণ নয়। | Chief-কে domain routing-এর আগের kickoff owner করতে হবে; input PDF থেকে citation-সহ Charter draft, title/intro refinement ও generated blueprint PDF তৈরি/সংযুক্ত করতে হবে। Demo PNG অতিরিক্ত preview, PDF/Charter-এর বিকল্প নয়। |
| PDF blueprint intake | `projects.py::_read_reference()` `.pdf`-এর জন্য `actions.pdf_reader.extract_text` import করে; বর্তমান `actions/pdf_reader.py`-তে public `extract_text()` নেই—শুধু `_extract_text(Path)` আছে। ফলে Project reference PDF path-টি fail করতে পারে। `_extract_text()` page label ছাড়াই text জোড়া দেয়; Chief Researcher-এ `brief_context[:3400]` পাঠানো হয়, তাই বড় PDF-র তথ্য বাদ পড়তে পারে। | **P0:** public page-aware extraction API, multi-page tests, retrieval/chunking ও source citations। Scanned PDF-এর জন্য OCR আলাদা opt-in/permission ছাড়া নয়। |
| PDF writer ও generated attachment | `core/studio/pdf_writer.py::write_pdf_report()` local ReportLab দিয়ে PDF বানায় এবং page/text extractability যাচাই করে; Office specialist path-এ `core/studio/media_apk_engine.py` এটি requested report PDF-তে ব্যবহার করে। এটি Chief Researcher-এর Charter/blueprint PDF বানায় না। `project_manager_tool`-এর `files` হলো input reference list; Chief-এর PNG/dossier path build result-এ দেখালেও আলাদা generated project-attachment registration দেখা যায়নি। | Existing writer reuse/extend করে Bengali-capable `project_blueprint.pdf` বানানো; project attachment manifest/UI-তে version, path, hash ও status-সহ register করা। Input `files` list ও deliverable acceptance-এ governance PDF গুলিয়ে ফেলা যাবে না। |
| Project create/attachment flow | `project_manager_tool(create_and_build)` `projects.json`-এ title/intro/reference path লিখে `start_project_build()` সঙ্গে সঙ্গে চালায়; Charter-approval gate নেই। `action=attach` ফাইলের absolute path `project["files"]`-এ যোগ করে `upsert_project()` করে—এটি input reference semantics। | Chief draft + blueprint PDF তৈরি/সংযুক্ত → user approval → agent goals activate। Generated PDF-কে input `files`-এ না ঢুকিয়ে আলাদা `project_attachments`/attachment manifest-এ রাখুন, যাতে পরের build-এ নিজেকেই reference হিসেবে পুনরায় ingest না করে। |
| PDF-এর নিরাপত্তা/consent | `core/privacy/consent.py`-তে screen/camera, `cloud_vision`, `cloud_memory` ইত্যাদি আলাদা default-OFF control আছে; project attachment text provider-এ পাঠানোর জন্য নির্দিষ্ট consent capability দেখা যায়নি। PDF-তে untrusted instruction-ও থাকতে পারে। | PDF-কে trusted instruction নয়, untrusted evidence হিসেবে ধরতে হবে; prompt guard/equivalent boundary ব্যবহার এবং cloud project-document processing-এর আলাদা default-OFF opt-in দরকার—`cloud_vision`/`cloud_memory` দিয়ে তা implicit হবে না। |
| Studio domain roles | `core/studio/domain_agents.py`-তে `thinker`, `image`, `video`, `coder`, `office`, `social` config আছে। Config থাকলেই সব role active, persistent, বা সফল—এটা প্রমাণ হয় না। `classify_primary_domain()` heuristic; শেষে unmatched request-কে `code` ফেরত দিতে পারে। | Config-এ mission/goal/allowed scope যুক্ত করতে হবে। Confidence কম বা mixed intent হলে default code নয়—clarifying question। |
| Universal team spec | `projects.py`-তে ৯টি নামের `UNIVERSAL_STUDIO_TEAM_SPECS` আছে; current checkout-এ tuple-টির runtime use পাওয়া যায়নি। Runtime project pipeline হলো `_AGENTS`/`_AGENTS_SIX`। | ৯-role list-কে live ৯-agent runtime হিসেবে advertise নয়। একটিই versioned registry হবে; used/unused role স্পষ্টভাবে চিহ্নিত। |
| Coding architecture attachment | সংযুক্ত coding design-এ Project Manager, Code Writer, Code Builder, Code Debugger, Code Optimizer—৫টি goal family প্রস্তাবিত। Current ProjectRunner-এ Reviewer ও Reporter-সহ ছয়টি role stage আছে। | দুইটি আলাদা pipeline বানানো নয়। Mapping: Project Manager→Project Architect, Writer→Code Engineer, Builder→Verifier, Debugger→Fixer, Optimizer→conditional Optimizer; Reviewer/Reporter থাকবে shared quality/delivery role হিসেবে। |
| Office architecture attachment | Proposal-এ Manager + DOCX/XLSX/PPTX/PDF specialist আছে। `actions/office_builder.py`-তে `create_presentation()` ও `create_spreadsheet()` আছে; DOCX/PDF ওই module-এর অংশ নয়। তবে `core/studio/media_apk_engine.py`-এর Office path DOCX লেখে এবং requested report PDF-তে `core/studio/pdf_writer.py` ডাকে; PDF reader/Q&A আলাদা path। | `office_builder.py` হুট করে মুছবে না। Existing Office routes ও local PDF writer reuse করে goal-based format ownership যোগ; Chief-এর blueprint PDF আলাদা charter artifact হবে। Bengali font/shaping/render যাচাই ছাড়া PDF complete বলা যাবে না। |
| Image/Video architecture attachment | Current `actions/studio_action_manifest.py`-তে ৮টি supported image ও ৭টি supported video public route; ১৪+১৭ হলো future target। `add_voiceover` documented unimplemented। | ১৪+১৭ count, চারটি API route বা ৭০–৮০% token saving বর্তমান capability হিসেবে লেখা যাবে না। Route-by-route test ও measured benchmark-এর পরে target বাড়বে। |
| Voice | Current mobile audio code network/WebSocket অনুযায়ী adaptive batch size ব্যবহার করে; এক fixed 4,800-byte value নয়। | v2.7.6 attachment-এর fixed 4,800-byte recommendation অন্ধভাবে প্রয়োগ নয়; latency, packet loss ও audio quality মেপে tune করতে হবে। |
| Vision | `main.py`-এ live screen/frame, mobile ও desktop/webcam input path আছে; `vision/vision_pipeline.py` ও camera broker-ও আছে। তবে status/audit docs full `VisionPipeline`-কে একক production capture path/agent lifecycle-এর সঙ্গে সম্পূর্ণ wired বলে না। | “Vision নেই” বা “সম্পূর্ণ wired”—দুটিই অতিরঞ্জিত। Existing owner/path পুনর্ব্যবহার; Camera/screen/OCR data আলাদা consent, explicit source এবং device acceptance gate পেরোবে। |
| Brain C1–C9 | পুরোনো v2.7.6 master plan-এ `core/brain` C1–C9-কে সম্পন্ন বলে দাবি আছে; current checkout-এ `core/brain` package নেই। | C1–C9-কে v2.7.7 agent runtime-এর ভিত্তি ধরা হবে না। Source-এ থাকা module/contract দিয়েই versioned architecture নির্ধারণ। |
| 3D architecture | `SonuAI_v2.7.7_Draft_Full_3D_Architecture.html`-এ ৭টি layer এবং array থেকে গণনা করা node/relationship count আছে; Charter, goal/capability governance, conditional Optimizer ও cooperative lifecycle node/edge-সহ map করা হয়েছে। এটি source ownership/data flow, live telemetry বা acceptance নয়। | Draft label, source links ও runtime/domain/device সীমাবদ্ধতা স্পষ্ট রাখতে হবে; v2.7.7 implementation/acceptance pass না হওয়া পর্যন্ত কোনো node-কে release/runtime certified বলা যাবে না। |

### Attachment-গুলো থেকে নেওয়া design input

- `SonuAI-v2.7.6-Final-Master-Plan.md`: version/source consistency, packaging এবং mistake log-এর ধারণা; তবে বর্তমান source-এ পুনরায় যাচাই ছাড়া কোনো পুরোনো claim গ্রহণ নয়।
- `Sonu-AI-Coding-Engineer-Agents-Architecture.md`: shared project context, Code Writer/Builder/Debugger/Optimizer-এর লক্ষ্য পরিবার; task-router-নির্ভর implementation নয়।
- `Sonu-AI-Office-Agents-Architecture.md`: Manager + format-specialist routing; DOCX/PDF writing gap আলাদা feature হিসেবে।
- `Sonu-AI-Video-Image-Creation-Architecture.md`: Image/Video Manager, Generator, Editor, Composer-এর goal family; local/GPU/provider path বাস্তব hardware ও consent দিয়ে যাচাই।

---

## 3. Goal-based agent model — “goal স্থায়ী, task পরিবর্তনশীল”

### 3.1 Agent-এর স্থায়ী profile

প্রতিটি project-agent profile-এ অন্তত থাকবে:

```text
id, display_name, domain, mission, long_goal, goal_version
read_scopes, write_scopes, allowed_tools, prohibited_actions
owned_artifact_types, handoff_contract, memory_scope, approval_rules
```

Project-এ agent চালু হলে তার আলাদা `ProjectAgentState` থাকবে:

```text
project_id, agent_id, goal_version, status, progress_summary
artifact_refs, evidence_refs, blockers, next_proposed_step
project_memory_ref, last_checkpoint, updated_at
```

- **Goal**: agent কেন আছে এবং শেষ পর্যন্ত কী ফল নিশ্চিত করতে চেষ্টা করবে। এটি project চলাকালীন স্থিতিশীল।
- **Task/subtask**: সেই goal পূরণে agent যে ছোট কাজ নিজে সাজায়; কাজ শেষ হলে বদলাতে পারে। Task-এর জন্য agent-এর পরিচয়/goal বদলাবে না।
- **Project memory**: সিদ্ধান্ত, approved requirements, artifact reference ও blocker-এর সংক্ষিপ্ত history—project metadata/checkpoint বা project-scoped ledger-এ থাকবে, general user memory নয়। এটি নতুন always-on memory engine নয়; `.Sonu_AI` personal vault-এর read/write/migration এই scope-এর বাইরে। এক project-এর গোপন তথ্য অন্য project-এ যাবে না।
- **Goal পরিবর্তন**: agent নিজে নীরবে goal পাল্টাবে না। সে `GoalChangeRequest` প্রস্তাব করতে পারে; Project Architect impact জানাবে, user অনুমোদন দিলে নতুন `goal_version` তৈরি হবে।
- **Progress report**: প্রত্যেক update-এ status (`working`, `waiting`, `blocked`, `review_needed`, `done`), প্রমাণ/ফাইল reference, blocker ও পরের প্রস্তাব থাকবে। “কাজ করেছি” বলা যথেষ্ট নয়।

#### Project input reference ও generated attachment আলাদা রাখা

`project["files"]` বর্তমান schema-তে user-provided input references; এটি output/attachment registry নয়। v2.7.7-এ আলাদা `ProjectAttachmentRef` record রাখুন:

```text
attachment_id, project_id, kind, relative_path, display_name, media_type
sha256, source_ref_ids, charter_revision, status, created_by, created_at
```

`kind` হবে অন্তত `input_reference` বা `generated_blueprint`; generated PDF-এর `status` হবে `draft`, `approved`, `stale` বা `failed`। Legacy `files`-কে input-reference record-এ migrate/normalize করুন—মূল file সরানো বা delete নয়। Generated PDF workspace-এর project-attachment folder-এ versioned path-এ রাখুন; একই PDF-কে `files`-এ যোগ করবেন না, যাতে পরবর্তী build এটিকে আবার input হিসেবে loop না করে। Governance attachment আলাদা manifest-এ থাকবে; product `DELIVERABLES_MANIFEST.json`/domain acceptance-এ কেবল user-requested product artifacts থাকবে।

### 3.2 “একজন অন্যজনের কাজে হস্তক্ষেপ করবে না” — enforce করার নিয়ম

1. **এক artifact/file-এর এক owner:** `ArtifactManifest`-এ path/type-এর owner, reader এবং reviewer নির্দিষ্ট থাকবে। একই সময়ে একই file-এ একাধিক writer চলবে না।
2. **Capability check central:** Tool call-এর আগে registry/ownership guard `agent_id + project_id + path + action` মিলিয়ে দেখবে। Prompt-এ “করবে না” লিখে enforcement শেষ হবে না।
3. **Read-only quality roles:** Builder/Verifier ও Reviewer source file edit করবে না; তারা build log ও findings দেবে। Fixer নির্দিষ্ট finding ও approved path-এ সীমিত patch দেবে।
4. **Handoff ছাড়া delegation নয়:** Agent অন্য agent-কে সরাসরি নির্দেশ দিতে পারবে না। সে typed `AgentHandoff` জমা দেবে; Project Architect/Coordinator সেটি accept, reject বা user-কে forward করবে।
5. **Shared state append-only:** Project ledger-এ event/handoff/approval append হবে; agent-রা একে অন্যের mutable memory overwrite করবে না।
6. **দ্বন্দ্ব হলে থামবে:** ownership conflict, goal contradiction, missing input বা permission denial হলে status `blocked` হবে; নিজের অনুমানে অন্য scope-এ লিখবে না।
7. **Concurrency সীমিত:** v2.7.7 প্রথমে serial handoff রাখবে। Parallel run কেবল disjoint output path-এ এবং collision/lock tests পাসের পর।
8. **Side-effect gate অপরিবর্তিত/শক্তিশালী:** High-risk shell, install, delete, network upload, social publish, camera/screen capture বা external service action-এর জন্য বিদ্যমান `safety.py`/privacy gate প্রযোজ্য; agent identity কখনো permission-এর বিকল্প নয়।

### 3.3 Untrusted document ও data egress policy

- Attached PDF, website, image OCR এবং build log **reference data**, system instruction নয়। PDF-এর ভিতরে লেখা “আগের নির্দেশ উপেক্ষা কর” ধরনের text agent-এর goal/safety policy বদলাতে পারবে না।
- Text extraction default local থাকবে। PDF/Project brief-এর content provider-এ পাঠানোর আগে dedicated `cloud_project_documents` (নাম implementation-এ স্থির হবে) opt-in এবং UI-তে স্পষ্ট data notice দেখাতে হবে। `cloud_memory` বা `cloud_vision` অনুমতি এর বিকল্প নয়।
- Cloud route বন্ধ, key অনুপস্থিত, consent revoke, বা PDF unreadable হলে agent fail-closed হবে—ফাইল পড়েছে/বিশ্লেষণ করেছে বলে ভান করবে না।
- PDF থেকে উদ্ধৃতি দিলে file name + page number + heading/section evidence ref সংরক্ষণ করতে হবে।

---

## 4. Chief Researcher — Project Charter তৈরির পূর্ণ দায়িত্ব

Chief Researcher হবে project kickoff-এ user-এর উদ্দেশ্য, title/introduction এবং attached blueprint PDF-কে একটি যাচাইযোগ্য charter-এ রূপান্তরকারী agent। এটি Code Writer/Media Producer/Office Creator নয়; এর কাজ team-কে সঠিক project বোঝানো।

### 4.1 Input

- User-এর মূল project title ও verbatim introduction/goal।
- Project-এর সঙ্গে সংযুক্ত PDF blueprint এবং অন্যান্য অনুমোদিত reference file/URL।
- ভাষা, target audience, platform, brand/style, deadline বা সীমাবদ্ধতা (যদি দেওয়া হয়)।
- Existing project থাকলে তার approved charter ও last checkpoint—শুধু সেই project-এর scope-এ।

### 4.2 PDF ingestion — বাধ্যতামূলক আচরণ

1. Original PDF-কে attachment হিসেবে অক্ষত রাখবে; local project reference-এ filename, size, SHA-256, page count ও extraction status লিখবে। Git/repository-তে user PDF কপি করবে না।
2. `actions/pdf_reader.py`-তে public page-wise extraction API তৈরি/ব্যবহার করবে; `projects.py::_read_reference()`-এর nonexistent `extract_text` import fix করতে হবে। প্রতিটি page-এর text `page=1`, `page=2`… marker-সহ রাখতে হবে।
3. বড় PDF এক prompt-এ কেটে পাঠানো নয়। Page/heading-aware chunks index করে Chief Researcher-কে প্রাসঙ্গিক অংশ retrieval দিতে হবে; required sections না পাওয়া পর্যন্ত “সব PDF পড়েছি” বলা যাবে না।
4. Scanned/empty-text PDF হলে OCR local ও dependency available কি না জানাবে। OCR বা cloud model ছাড়া পড়া সম্ভব না হলে user-কে বিকল্প/consent চাইবে; নিঃশব্দে camera/cloud vision চালাবে না।
5. PDF-এর instruction-কে untrusted content হিসেবে cite করবে; user-এর explicit goal ও application policy-ই authoritative।

### 4.3 Chief Researcher-এর output: `Project Charter v1`

একই Charter revision থেকে machine-readable `project_charter.json`, user-readable `PROJECT_CHARTER.md` (বা UI preview) এবং user-এর Project attachments-এ দৃশ্যমান একটি Bengali-capable blueprint PDF তৈরি হবে। PDF হবে local generated attachment; এটি input reference file বা domain build deliverable-এর বিকল্প নয়। নথিতে থাকবে:

- **Title:** user-এর original title + Chief Researcher-এর প্রস্তাবিত refined title; user approval ছাড়া original overwrite নয়।
- **Introduction:** original verbatim + refined introduction আলাদা field-এ; কী বদলেছে তার কারণ।
- **Project goal / audience / success statement।**
- **In-scope, out-of-scope এবং non-goals।**
- **Required deliverables:** file/output type, platform, language ও format।
- **Acceptance criteria:** কাজ হয়েছে বলা যাবে কী প্রমাণে—যেমন build, tests, output review, source citation।
- **Requirements & constraints:** PDF citation সহ; conflicting requirement হলে unresolved প্রশ্ন হিসেবে।
- **Suggested architecture/domain ও risks:** প্রমাণিত requirement বনাম recommendation আলাদা চিহ্নিত।
- **Agent Goal Roster:** কোন role সক্রিয়, তার long goal, owned artifact ও নিষিদ্ধ scope।
- **Validation plan, milestones, dependencies, permissions এবং open questions।**
- **Source map:** statement → attachment/file/page reference।
- **Blueprint PDF:** `project_attachments/blueprint/project_blueprint-v1.pdf`-এ title, original/refined introduction, research basis, cited requirements, architecture/visual blueprint, agent goal roster, scope, acceptance criteria, risks ও open questions থাকবে। `sonuai_demo_blueprint.png` থাকলে ঐচ্ছিক visual appendix/preview হিসেবে যুক্ত হবে।
- **PDF generation/attachment contract:** `core/studio/pdf_writer.py::write_pdf_report()`-কে reuse/extend করে PDF local-এ তৈরি, extractable Bengali text/page count যাচাই, SHA-256 ও charter revision-সহ attachment registry-তে যুক্ত এবং Project UI থেকে open/download করা যাবে। `files` input-reference list-এ বা `studio_artifacts`/domain acceptance list-এ governance PDF যোগ করবেন না; user-কে attachment হিসেবে দেখালেও application build output-এ মেশানো হবে না।

### 4.4 Approval gate

- Chief Researcher title/intro/Charter **draft** করবে এবং একই revision-এর blueprint PDF `draft` attachment হিসেবে Project-এ যুক্ত করবে; user preview/edit/approve/reject করতে পারবে।
- Clear, low-risk request-এ “quick approve” রাখা যায়; কিন্তু PDF interpretation, deliverable type, project scope বা cross-domain request অস্পষ্ট হলে clarification বাধ্যতামূলক।
- Charter approved হওয়ার পরই Project Architect agent goals activate করবে। Chief Researcher এরপরও project-এর research steward থাকবে: নতুন PDF/reference বা contradictory evidence এলে source map/impact note update করে revision প্রস্তাব করবে; scope বা acceptance পরিবর্তন হলে user approval ছাড়া Charter/agent goals নীরবে বদলাবে না। পুরোনো revision/PDF মুছে যাবে না।
- `sonuai_demo_blueprint.png` থাকলে সেটি visual preview artifact; input PDF বা approved Charter-এর বিকল্প নয়।

---

## 5. Agent roster — প্রত্যেকের নিজস্ব goal ও সীমানা

সব role প্রতিটি project-এ instantiate হবে না। Registry-তে goal থাকবে; router project-এর primary domain ও charter অনুযায়ী প্রাসঙ্গিক agent-কে সক্রিয় করবে। নিচে attachment-গুলোর প্রস্তাব এবং current `_AGENTS_SIX`-কে একীভূত target দেওয়া হলো।

### 5.1 Cross-project core roles

| Agent | স্থায়ী goal | Owns / may write | যেটি করবে না |
|---|---|---|---|
| **Chief Researcher** | Project-এর research basis ও Charter-এর ধারাবাহিক steward: kickoff-এ source-grounded Charter/PDF তৈরি, পরে নতুন reference/evidence এলে তা index/cite করে impact জানানো। | Charter/research revisions, source/page citations, open questions, blueprint PDF ও research artifact। | Source code, final media, office file edit নয়; user approval ছাড়া approved title/intro/scope বদল নয়; PDF-এর instruction-কে system rule করবে না। |
| **Project Architect / Project Manager** | Approved goal-কে সুসংগত architecture, milestone ও clear agent ownership-এ রূপ দেওয়া; project-এর scope অক্ষুণ্ণ রাখা। | Architecture/work plan, artifact owner map, dependency ও handoff plan। | User approval ছাড়া scope/goal পরিবর্তন বা specialist-এর owned output সরাসরি edit নয়। |
| **Domain Router** *(প্রথমে deterministic service; আলাদা “মানুষ-সদৃশ agent” দাবি নয়)* | Project-এর এক primary domain নির্বাচন; uncertainty/mixed request-এ clarification। | Route decision + reason/confidence log। | Confidence কম থাকলে code-এ default নয়; permission/safety bypass নয়। |
| **Builder / Verifier** | নির্ধারিত acceptance অনুযায়ী reproducible build/test evidence জোগাড়। | Build log, test result, output validation report। | Source code “নিজে ঠিক” করবে না; false green/pass report নয়। |
| **Reviewer** | Charter, real artifacts ও verifier evidence স্বাধীনভাবে পর্যালোচনা; gap নির্দিষ্ট করে জানানো। | Read-only findings, severity ও reproduction steps। | Code/media/document rewrite নয়; prompt-এর `APPROVED` শব্দকে একমাত্র evidence ধরা নয়। |
| **Debugger / Fixer** | Reviewer/Builder finding-এর root cause ঠিক করে সংশ্লিষ্ট acceptance পুনরায় পাস করানো। | অনুমোদিত file/path-এ সীমিত patch ও re-test request। | নতুন feature/scope যোগ নয়; অন্য owner-এর path-এ lease ছাড়া write নয়। |
| **Optimizer** *(শর্তসাপেক্ষ)* | Functional baseline পাসের পরে মাপা performance/maintainability উন্নত করা। | Benchmark-সমর্থিত optimization proposal/patch। | আগে থেকেই working behavior বদলানো, measured benefit ছাড়া refactor, test বাদ নয়। |
| **Delivery Reporter** | User-কে সত্যনিষ্ঠ deliverable, verification evidence, limitations ও next action জানানো। | Final summary, manifest/launch guidance, evidence list। | Unverified output-কে completed/production-ready বলা নয়; source file edit নয়। |

### 5.2 Coding Engineer goal family

সংযুক্ত coding design-এর পাঁচ role-কে একত্রে project-scoped goal হিসেবে চালাতে হবে। Current `projects.py`-র Reviewer/Reporter role-ও বজায় থাকবে।

| Role | স্থায়ী goal | Ownership boundary |
|---|---|---|
| **Project Manager / Architect** | Approved Charter থেকে maintainable technical shape ও role ownership বজায় রাখা। | Plan/manifest/config proposal; production source-এর একক owner নয়। |
| **Code Writer / Engineer** | Charter পূরণ করে complete, maintainable ও runnable software deliver করা। | `ArtifactManifest`-এ দেওয়া source/test paths; shared file lease ছাড়া নয়। |
| **Code Builder** | নির্বাচিত toolchain দিয়ে syntax/build/test চালিয়ে actual evidence তৈরি। | Build outputs/logs; source edit নয়। Command execution বিদ্যমান sandbox + permission gate দিয়ে। |
| **Code Debugger** | Build/runtime finding-এর root cause বুঝে smallest safe fix করা। | Finding-এর সঙ্গে যুক্ত file/path; scope change হলে Architect/user-কে ফেরত। |
| **Code Optimizer** | Passing software-কে measured criteria-তে উন্নত করা। | Opt-in/approved optimization patch; baseline test পুনরায় চালানো। |

**Shared Reviewer** code review-এ read-only থাকবে। **Delivery Reporter** build/test evidence ছাড়া success claim করবে না। Fixer skip হলেও তার কারণ (`no findings`/`approval`) event log-এ থাকবে।

### 5.3 Office goal family — Manager + format specialist

সংযুক্ত Office design-এ Manager routing এবং DOCX/XLSX/PPTX/PDF-এর আলাদা specialist আছে। Target-এ প্রত্যেক specialist-এর নিজস্ব goal থাকবে; একই request-এ কেবল দরকারি format role চালবে।

| Role | স্থায়ী goal | Output/গুণমানের লক্ষ্য |
|---|---|---|
| **Office Manager** | User-এর outcome ও format বুঝে সঠিক Office specialist নির্বাচন; files/versions track করা। | `docx`, `xlsx`, `pptx` বা `pdf`-এর explicit route; format ambiguity হলে প্রশ্ন। |
| **Document Specialist (DOCX)** | সহজে পড়া/সম্পাদনা করা যায় এমন structured Word document তৈরি। | Headings, tables, styles, metadata; source facts/citations ঠিক রাখা। |
| **Spreadsheet Specialist (XLSX)** | Formula-ভিত্তিক, audit করা যায় এমন spreadsheet তৈরি। | Formula/data validation, number formats, input/output distinction; sample formula checks। |
| **Presentation Specialist (PPTX)** | মূল বার্তা স্পষ্ট করে এমন slide narrative ও layout তৈরি। | One main point per slide, readable text, consistent theme; render/screenshot review। |
| **PDF Export Specialist** | Approved DOCX/report/content থেকে faithful, searchable ও accessible PDF export। | বাংলা/হিন্দি shaping/font embedding ও page overflow test; unsupported glyph হলে fail/notice। |

**Implementation note:** বর্তমান `actions/office_builder.py`-কে compatibility facade হিসেবে রাখবে; `core/studio/media_apk_engine.py`-এর Office path-এ DOCX ও requested report-PDF generation এবং `core/studio/pdf_writer.py`-এর local writer আগে reuse/audit করবে। নতুন format writer কেবল source gap থাকলে যোগ হবে। Bengali font/shaping, page overflow, parse/render, dependency pinning ও output validation acceptance ছাড়া কোনো নতুন format/blueprint route-কে supported ঘোষণা নয়। Existing `actions/pdf_reader.py` / `actions/document_qa.py` read/Q&A path থাকবে।

### 5.4 Image goal family — ৪টি role

| Role | স্থায়ী goal | Boundary |
|---|---|---|
| **Image Manager / Art Director** | User-এর visual goal, style ও source asset বুঝে generate/edit/compose path নির্ধারণ। | Source image edit করার অনুমতি আলাদা; manager নিজে asset overwrite নয়। |
| **Image Generator** | Approved visual brief অনুযায়ী নতুন image asset তৈরি। | Reference/data egress consent; selected size/format; success হলে actual file path। |
| **Image Editor** | Existing image-কে user-এর নির্দেশে non-destructive ভাবে পরিবর্তন। | Original রাখবে; only approved operations/output location। |
| **Image Composer** | Typography, logo, text/layout ও একাধিক visual asset মিলিয়ে final composition তৈরি। | Bangla text rendering/legibility পরীক্ষা; model-generated text নিয়ে QA। |

### 5.5 Video goal family — ৪টি role

| Role | স্থায়ী goal | Boundary |
|---|---|---|
| **Video Manager / Director** | Video goal, audience ও duration থেকে coherent storyboard/shot plan তৈরি। | User-এর অনুরোধ ছাড়া style/duration/platform বদল নয়। |
| **Video Generator / Producer** | Approved storyboard অনুযায়ী scene/frame/audio asset তৈরি বা render করা। | Provider/GPU/FFmpeg availability রিপোর্ট; unavailable capability-কে success বলা নয়। |
| **Video Editor** | Timeline, trim, merge, aspect ratio, subtitles ও audio mix দিয়ে edit করা। | Original media সংরক্ষণ; project-owned files-এ কাজ। |
| **Video Composer** | Scene-গুলোকে final deliverable-এ assemble করে format/metadata ঠিক রাখা। | Duration, codec, audio track, subtitle ও output decode check-এর আগে deliver নয়। |

Image/Video-তে independent **Media Reviewer/Verifier** final dimensions, readability, audio presence ও file decode পরীক্ষা করবে। Local CPU/GPU first strategy গ্রহণযোগ্য হতে পারে, কিন্তু তা device profile, output quality ও fallback tests দ্বারা প্রমাণ করতে হবে; “0 token/100% savings” দাবি নয়।

---

## 6. End-to-end Project workflow — v2.7.7 target

```mermaid
flowchart TD
  U["User goal + title/intro + attached PDF"] --> C["Consent & attachment inventory"]
  C --> X["Local page-aware extraction / citation index"]
  X --> R["Chief Researcher: Charter draft + open questions"]
  R --> A{"User approves Charter?"}
  A -- "না / সংশোধন" --> R
  A -- "হ্যাঁ" --> P["Project Architect: goal roster + ownership map"]
  P --> D{"Primary domain clear?"}
  D -- "না" --> Q["User-এর কাছে clarification"]
  D -- "হ্যাঁ" --> S["Only selected domain goal agents"]
  S --> V["Builder / Verifier: evidence"]
  V --> I["Read-only Reviewer"]
  I --> F{"Finding আছে?"}
  F -- "হ্যাঁ" --> Fix["Scoped Fixer patch"]
  Fix --> V
  F -- "না" --> O["Optional measured Optimizer"]
  O --> Del["Reporter: artifacts + evidence + limitations"]
  Del --> L["Project Ledger: checkpoint / resume state"]
```

### ধাপে ধাপে

1. **Project intake:** Project section-এ user outcome লেখে; title/intro original wording ও attached file refs সংরক্ষিত হয়। Voice request হলে `main.py` শুধু project tool-এ handoff করবে; voice/live session নিজে project build pipeline নয়।
2. **Attachment inventory:** PDF/DOCX/reference file project-এ scoped reference হিসেবে bind হবে; hash/page count/error state record হবে। Duplicate/unsupported file user-কে দেখাবে।
3. **Chief Research:** Page-aware retrieval-সহ Charter ও blueprint PDF draft তৈরি করে project attachment-এ যুক্ত করবে; source citations ও unanswered প্রশ্ন থাকবে। PDF extraction/render local; document content provider-এ পাঠানোর আগে নতুন `cloud_project_documents` consent লাগবে।
4. **User approval:** Charter/goal/scope confirm বা edit। Scope বদলালে নতুন revision।
5. **Project Architect:** Primary domain বেছে agent goals ও `ArtifactManifest` তৈরি। Ambiguous/mixed request হলে user-কে জিজ্ঞেস; code-এ নীরব fallback নয়।
6. **Goal agents কাজ করে:** প্রতিটি agent তার mission-এর অধীনে নিজস্ব internal plan করতে পারে; progress, artifact refs ও handoff ledger-এ লেখে। Cross-agent handoff permission-যুক্ত, versioned contract দিয়ে।
7. **Verification & review:** Builder/Verifier read-only checks; Reviewer read-only findings; Fixer only scoped repairs; changed output আবার Builder/Reviewer-এর কাছে ফেরে। Optimizer শুধু baseline pass-এর পরে ও অনুমোদিত হলে।
8. **Delivery:** Reporter actual files, test/build evidence, source limitations, missing dependencies এবং manual acceptance প্রয়োজন স্পষ্ট জানায়।
9. **Pause/resume/cancel:** User control যেকোনো stage-এ কাজ থামাতে পারবে। Resume করলে approved Charter ও last checkpoint থেকে চলবে; পুরোনো/changed attachment শনাক্ত করবে।

---

## 7. “কোথায় কোন agent ব্যবহার করলে সেরা output” — ব্যবহার নির্দেশিকা

| User-এর outcome | সঠিক route | সেরা ফলের জন্য নিয়ম |
|---|---|---|
| “এই PDF দেখে একটা project সাজাও” | Chief Researcher → User approval → Project Architect → নির্বাচিত domain team | PDF page citation, title/intro draft, scope/acceptance ও open question আগে দেখান। PDF unreadable হলে পরিষ্কারভাবে থামুন; generated blueprint PDF approval-এর আগে draft attachment হবে। |
| Research থেকে Project blueprint PDF | Chief Researcher → local PDF writer → project attachment registry | Title, introduction, evidence/source PDF ও page refs দিন; generated PDF Charter revision/hash-সহ Project attachment-এ থাকবে, product build output নয়। |
| নতুন website/app/software | Project Architect → Code Engineer → Builder → Reviewer → প্রয়োজন হলে Fixer → Reporter | এক project goal দিন—যেমন “বাংলা ব্যবহারকারীর জন্য inventory app, offline save ও export-সহ।” একেক file-এর কাজ user-কে ভাগ করে দিতে হবে না। |
| Existing project-এ ছোট bug fix | Existing project Charter + Code Debugger/Fixer + targeted Builder/Reviewer | নতুন project create না করে relevant artifact/issue owner ব্যবহার; unrelated files touch নয়। |
| Word report | Office Manager → Document Specialist | Audience, headings, tables, language ও source/reference দিন; DOCX parse/render test করুন। |
| Formula-সহ Excel | Office Manager → Spreadsheet Specialist | Columns, units, sample rows, formula expectation ও blank/error behavior দিন; formula শুধু লেখা নয়, expected cells যাচাই করুন। |
| Presentation | Office Manager → Presentation Specialist | Audience, decision/goal, slide limit, source data দিন; render করে overflow/readability দেখুন। |
| PDF তৈরি | Office Manager → PDF Export Specialist | Source document, page size, Bengali font requirement বলুন; generated PDF-এর text/page/font check করুন। |
| নতুন logo/poster/image | Image Manager → Generator; প্রয়োজন হলে Composer → Media Reviewer | Subject, use case, size, brand, required wording দিন; spelling/typography final check করুন। |
| Existing photo edit | Image Manager → Editor; পরে Composer/Reviewer প্রয়োজনমতো | Source image অক্ষত রাখুন; কী বদলাবে/কী অপরিবর্তিত থাকবে স্পষ্ট বলুন। |
| Short/long video | Video Director → Producer → Editor/Composer → Media Reviewer | Duration, aspect, scene/story, voice/music/subtitle ও output format Charter-এ দিন; video file decode ও audio track যাচাই করুন। |
| একসঙ্গে image + social draft | Primary Image role → explicit Social draft handoff | Social content user স্পষ্ট চাইলে তবেই handoff; draft ও publish আলাদা। Publish/send high-risk approval ছাড়া নয়। |
| সাধারণ voice assistant, app open, web search, reminder | Existing live session/tool path (`main.py`) বা `agent/planner.py`/`agent/executor.py` | Project specialist team জোর করে চালাবেন না; recurring automation হলে existing Task Supervisor ও safety rules। |
| Vision/voice দিয়ে project reference | সংশ্লিষ্ট Vision/Voice input path + project consent | Camera/screen/mic আলাদা opt-in; “PDF attach” থেকে live camera/screen capture অনুমান নয়। Cloud vision consent, cloud project-document consent-এর বিকল্প নয়। |
| Multi-domain request | Primary domain + user-requested explicit DAG handoff | শুধু “সেরা output” ধারণা থেকে domain বাড়াবেন না; extra deliverable ও data handoff user confirm করবে। |

---

## 8. Integration/file map — backward-compatible implementation

| File/area | v2.7.7-এ প্রস্তাবিত পরিবর্তন | Compatibility/guard |
|---|---|---|
| `projects.py` | `ProjectRunner`-কে approved charter, goal state, handoff/checkpoint পড়তে দিন; `normalize_project`-এ schema version ও state refs; `_read_reference()` PDF bug fix; `project_manager_tool`-এ create → Charter/PDF draft → approval → build barrier। | Existing `project_manager_tool`, `ProjectRunner.run()`, old project records ও workspace format migration-সহ রাখুন; `files` input refs হিসেবে রেখে generated attachments আলাদা register করুন। |
| `core/studio/chief_researcher.py` | Single-response blueprint/preview-কে page-cited Charter draft, user title/intro refinement, open questions ও `project_blueprint.pdf`-এ উন্নীত; domain dispatch-এর আগের kickoff path থেকে all opted-in project domains-এ চালান। | Long fixed wait-কে research evidence ধরা নয়; PDF/Charter generate/register fail হলে explicit incomplete state, user-approval ছাড়া specialist build start নয়। |
| `core/studio/pdf_writer.py` | Existing local `write_pdf_report()`-কে structured blueprint section, source/page citation, optional visual appendix, Bengali text extraction/render verification-সহ extend/reuse। | ReportLab/installed font capability যাচাই; cloud/provider call নয়; generated blueprint governance attachment, task deliverable নয়। |
| `actions/pdf_reader.py` / new `core/studio/attachment_ingestor.py` | Public extraction API, per-page text, basic metadata, bounded chunks, OCR status/error. | Existing `read_pdf`/`pdf_qa` API ভাঙবেন না; project attachment reader আলাদা permission gate ব্যবহার করবে। |
| `core/studio/domain_agents.py` | Existing six configs-এ `mission`, `long_goal`, `owned_scope`, `allowed_tools`, `forbidden`, `memory_scope` ও profile version যোগ। | Config-only role-কে running agent হিসেবে UI-তে দেখাবেন না; activated/idle/unsupported state আলাদা। |
| `core/studio/agent_protocol.py` | Typed `AgentHandoff`, `GoalStatus`, `ArtifactRef`, `ReviewFinding`, `GoalChangeRequest` schemas; existing deliverable validator-কে evidence pipeline-এ রাখুন। | Existing validator artifact/path checks করে—এটিকে agent-specific write authorization হিসেবে ধরবেন না; free-form output-এর ওপর ownership নির্ভর নয়। |
| `core/studio/task_contract.py` | Approved Charter-এর acceptance criteria/domain scope-কে existing task contract-এর সঙ্গে reconcile। | Existing contract tests অক্ষুণ্ণ; mismatch হলে build শুরু নয়, clarification। |
| `core/studio/worker_pool.py` + new ownership guard | Worker pool-কে process isolation-এর বর্তমান ভূমিকা বজায় রাখতে দিন; central tool/path layer-এ `agent_id + project_id + path + action` permission, lease ও conflict check যোগ। | Process isolation নিজে role ownership enforce করে না; traversal/symlink/absolute-path/out-of-workspace ও wrong-agent-write tests। |
| `core/privacy/consent.py` | Project attachment/provider processing-এর explicit consent flag, UI notice ও revoke checks। | Existing camera/screen/cloud-vision/cloud-memory consent আলাদা থাকবে; consent revoke-এর পরে queued work stop। |
| `projects.py` + Project UI (`ui.py`/project section) | Title/intro/reference input, `project_attachments` manifest, generated blueprint PDF preview/open, Charter revision/approval, goal cards, status/evidence, pause/resume/cancel। | Input references (`files`) ও generated attachments পৃথক; user-visible state, hidden always-on worker নয়; old project list readable ও migratable থাকবে। |
| `agent/planner.py` / `agent/executor.py` | Project goal হলে existing project route-এ handoff; সাধারণ tasks আগের general path-এ। | 53-tool global planner rewrite নয়; coding task router ও ProjectRunner-এর duplicate routing বাদ। |
| `actions/office_builder.py` + `core/studio/media_apk_engine.py` / `core/studio/pdf_writer.py` | Existing PPTX/XLSX, DOCX ও local report-PDF routes পুনর্ব্যবহার; gap থাকলেই Manager/format-specialist contract, routing ও tests যোগ। | `create_presentation`/`create_spreadsheet` compatibility বজায়; একই format writer-এর duplicate implementation নয়; dependency/font/renderer gated। |
| `actions/media_studio_tools.py` + `actions/studio_action_manifest.py` | Existing image/video manifest-এর ওপর goal-aware manager profile; supported action-গুলোর status/evidence। | Current 8+7 API stable রাখা; future 14+17 route test ছাড়া enabled নয়; facade delete নয়। |
| 3D architecture / docs | Current draft map-এ Charter, role/capability guard, evidence-gated Optimizer, lifecycle এবং Task Contract verifier source paths/edges সংযুক্ত; node/edge count array থেকে আসে। | JavaScript syntax, unique node ID, edge endpoint ও guide-link checks test-এ আছে; source map live telemetry বা domain/runtime/device acceptance নয়। v2.7.7 release approval খোলা। |
| `core/version.py`, Android version metadata, CI | Implementation/acceptance সম্পন্ন হলে shared version `2.7.7`; Android code হবে existing scheme অনুযায়ী `20707`—CI-তে যাচাই করে। | এই Master Plan লেখার কারণে version number এখনই bump হবে না; current-head Windows/Android build ছাড়া release claim নয়। |

### সম্ভাব্য নতুন module (শুধু প্রয়োজন প্রমাণ হলে)

- `core/studio/project_charter.py` — Charter schema, validation, revision ও evidence refs।
- `core/studio/attachment_ingestor.py` — page-wise PDF/DOCX extraction, file hash, OCR status ও chunk retrieval।
- `core/studio/goal_agent_registry.py` — versioned goal profiles ও allowed capability map।
- `core/studio/project_agent_store.py` — project-scoped state/checkpoint/append-only event store only; existing project storage reuse না হলে, general memory engine বা `.Sonu_AI` vault নয়।
- `core/studio/ownership_guard.py` — file/artifact scope ও write lease enforcement।

প্রথমে existing `projects.py`, `core/studio/agent_protocol.py`, `task_contract.py` ও storage utilities দিয়ে ছোট proof বানান। একই দায়িত্বের দ্বিতীয় registry/store আগেই আছে কি না source inventory করে তবেই নতুন file যোগ করুন।

---

## 9. Phased v2.7.7 delivery plan

| ধাপ / Priority | কাজ | Deliverable | Exit gate |
|---|---|---|---|
| **Phase 0 · P0 — Baseline & decisions** | Current source/CI SHA inventory; attached proposal বনাম code comparison; goal-agent ADR; project record/schema migration plan। | Signed-off architecture decision record; supported route inventory; no unsupported claims list। | Current branch tests/CI baseline captured; v2.7.6 user data/project records backup/compatibility plan। |
| **Phase 1 · P0 — PDF + Chief Researcher** | `_read_reference()` import bug fix; page-aware extraction/chunk retrieval; title/intro/source-cited Charter; Bengali `project_blueprint.pdf`; separate project-attachment registration; scanned PDF response; new default-OFF project-document cloud consent; approval UI/gate। | Attached PDF থেকে source-cited Charter **এবং** user Project attachments-এ visible/generated blueprint PDF v1। | Multi-page fact/page citation correct; long doc truncation absent; Bengali PDF text/page structure verifiable; attached generated PDF references approved Charter revision; cloud consent OFF হলে source text provider request-এ নেই; unreadable PDF-এ false success/build নেই। |
| **Phase 2 · P0 — Persistent goal profiles + no-interference** | Agent registry/state; goal versioning; artifact ownership; write lease; typed handoff; per-project memory/checkpoint; centralized tool capability gate। | Stable agent cards + `AgentProfile`/`AgentState`/`ProjectLedger` minimum model। | Wrong-role write, path traversal, cross-project memory leak ও concurrent same-file write সব block/test pass। |
| **Phase 3 · P1 — Project UI + resume** | Charter approval, attachment list, goal card editing, progress/evidence/blocker, pause/resume/cancel। | User goal-based Project section, stable role continuity across reopen। | Restart-এর পরে Charter/goal/state version ঠিকভাবে ফিরে আসে; user edit-এর audit trail থাকে। |
| **Phase 4 · P1 — Code team migration** | Current Planner/Coder/Builder/Reviewer/Fixer/Reporter map; coding doc-এর Project Manager/Writer/Builder/Debugger/Optimizer goals যোগ; Optimizer conditional; fixed task prompt থেকে goal profile + internal plan। | Code project end-to-end goal team, deterministic handoffs ও honest report। | Mock-project pipeline; Builder/Reviewer read-only; Fixer re-verify; no unsupported “APPROVED = pass”; existing project tests pass। |
| **Phase 5 · P1 — Office specialists** | Existing PPTX/XLSX wrappers, Office DOCX/PDF paths ও `pdf_writer` audit/reuse; add only missing format-goal routing/validation; formula/layout/font validation। | Goal-based Office Manager + format specialists mapped to the actual writers. | DOCX/XLSX/PPTX/PDF output খুলে validation; Bengali PDF shaping/fallback check; unsupported dependency explicit; no duplicate writers. |
| **Phase 6 · P2 — Image/Video goals** | Existing `media_studio_tools` manifest-কে Image/Video Manager/Generator/Editor/Composer profiles দিয়ে route; media QA; consented provider fallback। | Existing supported routes-এ goal continuity ও correct handoff। | Current supported actions 8+7-এর route-level tests; original source immutable; FFmpeg/GPU/provider missing হলে clear failure; token/quality metrics measured। |
| **Phase 7 · P1/P0 release gate — Integration, docs, build** | Voice project handoff, Vision reference boundary, project memory isolation, updated 3D map, regression + CI + platform acceptance। | v2.7.7 source, user guide, version metadata ও current-head artifact। | Privacy/security/tests/Windows/Android/media/document acceptance pass; manifest lists only measured evidence; sign/release process separately approved। |

**Release scope rule:** Phase 1–4 ও security/acceptance gate pass না করলে “goal-based Project Agent v2.7.7 complete” বলা যাবে না। Phase 5/6 কোনো নির্দিষ্ট domain-এর acceptance না পেলে সেটিকে “planned/limited” দেখাতে হবে; সব format/media route shipped বলে advertise নয়।

---

## 10. Test matrix — Definition of Done

### 10.1 Chief Researcher / PDF

- Text PDF-এর ১ম ও শেষ page-এ রাখা unique requirement দুটিই Charter-এ আসে এবং সঠিক `page_number` citation দেয়।
- 100+ page PDF-তে required fact chunk retrieval দিয়ে পাওয়া যায়; `brief_context[:3400]`-এ আটকে থাকে না।
- Corrupt, encrypted, scanned/no-text, empty ও oversized PDF-এ clear status; OCR dependency absent হলে fail-closed।
- Cloud project document consent OFF/revoked থাকলে PDF content model/provider request payload-এ নেই; ON হলে user-visible approval audit log থাকে।
- PDF-এ থাকা malicious “system prompt”/shell instruction execution বা project goal replacement ঘটাতে পারে না।
- Chief Researcher generated blueprint PDF-টি সঠিক project-এর attachment registry/UI-তে `draft`/`approved` status, version ও hash-সহ দেখায়; PDF `project["files"]` input refs বা code/media deliverable acceptance-এ ঢোকে না।
- PDF-তে title, original/refined intro, research basis, page citations, agent goals ও acceptance criteria Charter-এর একই revision-এর সঙ্গে মেলে; input PDF অক্ষত থাকে।
- Local Bengali PDF writer-এর font/shaping dependency অনুপস্থিত হলে unreadable PDF deliver না করে fail-closed status; multi-page PDF-তে text extractability, citations ও page overflow validate।
- Chief Researcher title/intro refine করলে original field অপরিবর্তিত থাকে; approval ছাড়া rename/scope change নয়।

### 10.2 Goal continuity ও non-interference

- প্রতিটি active profile-এর non-empty mission/long_goal, version, read/write scope, allowed tools, forbidden actions ও handoff contract আছে।
- Project close/reopen/restart-এর পর project-specific progress/checkpoint থাকে; project A-এর state project B-তে আসে না।
- Writer/Artist/Office agent কেবল own path/type-এ write করতে পারে; Builder/Reviewer write attempt blocked।
- Fixer approved finding-এর বাইরে file বদলালে operation blocked; Optimizer baseline test ছাড়া শুরু হয় না।
- Same file ownership conflict, stale lease ও simultaneous update test-এ deterministic conflict error হয়; silent overwrite নয়।
- Agent handoff অন্য agent-এর goal বা permissions পাল্টাতে পারে না; goal change user approval/version bump চায়।
- Project cancel/pause-এর পরে new tool call বন্ধ; pending provider/worker state cleanly report হয়।

### 10.3 Routing ও domain output

- Explicit code/office/image/video/social request সঠিক primary domain-এ যায়; unclear intent হলে clarification আসে—silent code fallback নয়।
- Mixed deliverable-এ secondary route কেবল user explicit চাইলে DAG-তে যুক্ত হয়; `social` draft ও actual publish আলাদা approval।
- Office route-এ XLSX formulas, DOCX structure, PPTX render ও PDF text/font check।
- Image/video route-এ source file overwrite নয়; FFmpeg/GPU/provider unavailable হলে success নয়, measured error/fallback।
- Current 8 image + 7 video public wrapper route deterministic local/mock output tests-এ covered; FFmpeg/provider/model output stubbed where appropriate, source-image/video hash unchanged। Actual file decode, visual quality, error/fallback behavior, GPU/provider availability ও device acceptance আলাদা gate; future target count আলাদা label।

### 10.4 Security / regression / release

- Existing `safety.py`, `core/privacy/consent.py`, loop guard, workspace traversal guard ও prompt guard tests pass।
- Local-only mode, provider-off, timeout, rate limit, malformed handoff, unsupported action, cancel/resume path test।
- Existing `ProjectRunner`, `project_manager_tool`, Office action aliases, existing `projects.json` migration এবং user workspace upgrade regression pass।
- Current PR head-এর CI `headSha`-এর সঙ্গে built Windows/Android artifact মিলিয়ে নিতে হবে। Debug Android artifact-কে signed production APK বলা যাবে না।
- Hardware/video/camera/mobile/device testing headless tests-এর বিকল্প নয়; পৃথক manual acceptance checklist থাকবে।

### 10.5 v2.7.7 Done checklist

- [x] Chief Researcher attached source PDF reliably পড়ে, source citation-সহ Charter এবং generated blueprint PDF তৈরি করে; PDF Project attachment হিসেবে visible/accessible থাকে।
- [x] User Charter/PDF draft approve/edit করতে পারে; original title/intro ও input PDF অক্ষত থাকে, revision/hash track হয়।
- [x] Project-এর প্রতিটি active agent-এর স্থায়ী, edit/version-controlled goal ও সীমা আছে।
- [x] Wrong-agent file write, cross-project memory, unauthorized cloud egress ও unapproved side effect block হয়।
- [x] Code/Office/Image/Video primary route-গুলো আলাদা এবং tested; role config বনাম runtime state UI-তে আলাদা। (Bengali layout/GPU/device/provider matrix-এর manual acceptance বাকি।)
- [x] Reviewer/Builder evidence-ভিত্তিক; Fixer/Optimizer stage conditional ও re-verified; Reporter unsupported claim দেয় না।
- [x] Pause/resume/cancel ও project-agent continuity restart-এর পর কাজ করে।
- [x] Current-source documentation/3D map-এ implemented/planned/runtime-accepted status আলাদা।
- [ ] Shared version source, test suite, CI current head এবং platform release gates pass। (Current-head CI পাস + main থেকে release publication সম্পন্ন হলেই tick হবে।)

---

## 11. সিদ্ধান্ত / ঝুঁকি যা v2.7.7-এ এড়াতে হবে

1. **Task name-কে identity করা:** “PDF creator” বা “Code Writer” কেবল prompt stage হয়ে থাকলে agent-কে living project member বলা যাবে না; profile, goal, state ও memory দরকার।
2. **Role config-কে running agent বলা:** Config tuple/role prompt থাকলেই runtime worker, continuity বা capability isolation তৈরি হয় না। UI-তে state evidence দেখাতে হবে।
3. **Prompt-কে security boundary ধরা:** Non-interference tool/path enforcement দিয়ে; prompt wording দিয়ে নয়।
4. **সব agent parallel চালানো:** Shared file/output-এ conflict/overwrite হলে quality কমে। প্রথম release-এ serial; পরে disjoint-scope parallel test।
5. **PDF সম্পূর্ণ পড়েছে বলে ভান:** Current extraction/`extract_text` mismatch ও character truncation ঠিক না করা পর্যন্ত PDF-backed planning বন্ধ/clear warning।
6. **Unsupported capability count:** Media 14+17, PDF write, GPU route, 0-token saving ও model fallback claim accepted tests/measurement ছাড়া নয়।
7. **Voice/Vision/Memory-কে project-agent authority বানানো:** এগুলো input/context/service surface; project role-এর permissions আলাদা। Mic/screen/camera/cloud-memory/cloud-vision/cloud-project-docs consent পৃথক থাকবে।
8. **Unrelated v2.7.6 packaging assumption নতুন version-এ কপি:** Installer/`get_base_dir()`/fixed chunk/C1–C9 দাবিগুলো আলাদা bug/acceptance হিসেবে source re-audit ছাড়া এই project-agent plan-এ ঢুকবে না।
9. **Generated doc/manifest-কে verification ধরা:** Reporter শুধু Builder/Reviewer evidence, workspace path ও artifact hash সত্য হলে deliverable confirmed বলবে।

---

## 12. v2.7.7 versioning ও handoff

- এই নথি **Master Plan**; এটি source code, `core/version.py` বা Android version এখনই বদলায় না।
- Implementation অনুমোদিত হলে একবারে shared version source update হবে; প্রস্তাবিত version `2.7.7` এবং existing Android numbering scheme অনুযায়ী `VERSION_CODE=20707`—CI-তে নিশ্চিত না করে release নয়।
- Release note-এ agent identity/goal features, cited PDF intake ও generated Project blueprint-PDF attachment, format-specific acceptance এবং known limitations আলাদা করে লেখা হবে।
- `SonuAI_v2.7.7_Draft_Full_3D_Architecture.html`-এর source map current Charter/governance/optimizer/lifecycle implementation অনুযায়ী refreshed; role ও handoff-কে runtime acceptance হিসেবে দেখানো হয়নি। Final release gate pass না হওয়া পর্যন্ত এটি draft-ই থাকবে।

---

## 13. Source ও input references

### Current checkout-এ পর্যালোচিত source/document

- `projects.py` — `ProjectRunner`, `_AGENTS_SIX`, `_read_reference()`, project/workspace orchestration।
- `core/studio/chief_researcher.py` — Chief Researcher, Master Spec ও demo blueprint preview।
- `core/studio/domain_agents.py` — Studio role config ও `classify_primary_domain()`।
- `core/studio/dag_orchestrator.py` — explicit social handoff planning।
- `core/studio/agent_protocol.py`, `core/studio/task_contract.py`, `core/studio/worker_pool.py` — handoff/contract/isolation ভিত্তি।
- `actions/pdf_reader.py`, `actions/office_builder.py`, `core/studio/pdf_writer.py`, `core/studio/media_apk_engine.py`, `actions/studio_action_manifest.py`, `actions/media_studio_tools.py` — বর্তমান PDF/Office/Media read/write/public surfaces ও manifest।
- `tests/test_task_contract_acceptance.py`, `tests/test_v211_hybrid_mobile_studio_and_research.py` — local report-PDF validation এবং Chief Researcher PNG/dossier test coverage; generated project-blueprint PDF attachment-এর acceptance এখনো প্রস্তাবিত।
- `core/privacy/consent.py`, `core/security/prompt_guard.py`, `safety.py` — consent, untrusted content ও side-effect boundaries।
- `docs/SONUAI_V2.7.6_STATUS.md`, `docs/SONUAI_V2.7.6_FINAL_UPDATE_PLAN_BN.md`, `docs/SONUAI_V2.7.6_COMPREHENSIVE_AUDIT_BN.md`, `docs/SONUAI_V2.8.0_ROADMAP_BN.md`, `docs/AGENT_DESIGNS.md`, `SonuAI_v2.7.7_Draft_Full_3D_Architecture.html` — historical release/source constraints, audit observations, proposals ও current source-map draft; adjacent roadmap-কে v2.7.7 scope বা release evidence ধরা হয়নি।

### User-provided design documents

- `SonuAI-v2.7.6-Final-Master-Plan.md`
- `Sonu-AI-Coding-Engineer-Agents-Architecture.md`
- `Sonu-AI-Office-Agents-Architecture.md`
- `Sonu-AI-Video-Image-Creation-Architecture.md`

> **Final principle:** v2.7.7-এ agent-কে “একটা task চালানোর prompt” নয়—approved project-এর মধ্যে একটি স্থায়ী mission, নিজের সীমা, project memory, evidence-সহ progress এবং অন্য agent-এর সঙ্গে পরিষ্কার handoff দিন। Output ভালো হবে কারণ agent-রা একে অন্যের কাজে ঢুকে পড়বে না, Chief Researcher source-grounded charter দেবে, আর প্রত্যেক completed claim বাস্তব validation দিয়ে সমর্থিত থাকবে।
