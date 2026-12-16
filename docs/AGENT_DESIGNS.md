# Sonu AI — এজেন্ট ডিজাইন প্রস্তাব (৩টি)

> প্রজেক্টের বর্তমান অবস্থা: `agent/planner.py` (৫ ধাপের পরিকল্পনা) → `agent/executor.py`
> (ধাপ বাস্তবায়ন + `error_handler` দিয়ে পুনর্বিন্যাস), `task_queue.py` (প্রায়োরিটি কিউ),
> `loop_guard.py` (একই কল/পিং-পং রোধ), `resilience.py` (সময়সীমা + retry)।
> নিচের ৩টি ডিজাইন সেগুলোর উপর ভিত্তি করে **নতুন ক্ষমতা** যোগ করে।

---

## ডিজাইন ১ — Supervisor–Worker মাল্টি-এজেন্ট
**"একজন পরিচালক, বিশেষজ্ঞ কর্মীদের দল"**

### কেন দরকার
বর্তমানে একটাই prompt-এ ৫৩টি টুলের তালিকা প্ল্যানার দেখে — ভুল টুল বেছে নেওয়ার
ঝুঁকি বেশি, prompt বড় (বেশি token + কম নির্ভুলতা)। প্রতিটি বিশেষজ্ঞ এজেন্ট নিজের
**ছোট prompt + সীমিত টুল-সেট** পাবে, ফলে দ্রুত ও নিরাপদ।

### ডায়াগ্রাম

```mermaid
flowchart TD
    U["🎙️ ব্যবহারকারীর কণ্ঠ / কমান্ড"] --> S

    subgraph SUP ["Level 1 — পরিচালনা"]
        S["🧠 Supervisor Agent<br/>intent শনাক্ত → goal ভাঙা → কর্মী নির্বাচন<br/>Gemini (ছোট prompt, শুধু routing)"]
    end

    S --> R["🔬 Research Agent<br/>web_search · browser_control<br/>read_document · youtube"]
    S --> A["⚙️ Automation Agent<br/>open_app · cmd_control<br/>file_controller · computer_settings"]
    S --> V["👁️ Vision Agent<br/>screen_process · vision_click<br/>vision_gesture · OCR"]
    S --> M["🧠 Memory Agent<br/>remember · recall<br/>schedule · reminder"]

    R --> AGG["🧩 Result Aggregator<br/>ফলাফল একত্র → সংক্ষিপ্ত উত্তর"]
    A --> AGG
    V --> AGG
    M --> AGG

    AGG --> OUT["🔊 কণ্ঠে উত্তর + UI লগ"]

    S -.->|সমান্তরল চালায়| Q["task_queue (priority)"]
    A -.->|HIGH risk → confirm_token| SAF["safety.py দরজা"]
    S -.->|একই কল বারবার → ব্লক| LG["loop_guard"]
```

### কাজের ধারা
1. ব্যবহারকারীর কথা শোনার পর Supervisor একটি Gemini কল করে → `{worker, subgoal, priority}` তালিকা তৈরি করে (সর্বোচ্চ ৪টি ধাপ)।
2. একই ধাপের কাজগুলো `asyncio.gather` + `task_queue` দিয়ে **সমান্তরল** চলে (গবেষণা ও মেমরি একসাথে)।
3. প্রতিটি Worker নিজের টুল-সেটের বাইরে কিছু করতে পারে না (বিল্ট-ইন নিরাপত্তা)।
4. Automation Worker যেকোনো HIGH-risk কলে `safety.py`-র `confirm_token` দিয়ে থামে।
5. Aggregator ফলাফল জুড়ে একটি সংক্ষিপ্ত উত্তর তৈরি করে → কণ্ঠে বলা হয়।

### কম্পোনেন্ট টেবিল
| কম্পোনেন্ট | দায়িত্ব | বিদ্যমান কোড থেকে পুনর্ব্যবহার |
|:--|:--|:--|
| `Supervisor` | intent classify + plan → worker assignment | `planner.py`-এর prompt-প্যাটার্ন, `create_plan()` |
| `Worker` (×৪) | নিজস্ব prompt + সীমিত টুল-সেট দিয়ে কাজ | `executor.py`-এর `_execute_step()` |
| `Aggregator` | ফলাফল একত্র করে চূড়ান্ত উত্তর | নতুন (ছোট) |
| `task_queue` | সমান্তরল কাজ + priority | **বিদ্যমান** `task_queue.py` |
| `safety` / `loop_guard` / `resilience` | ঝুঁকি দরজা, লুপ-রোধ, timeout | **বিদ্যমান** (অপরিবর্তিত) |

### যোগ করার স্থান
```
agent/supervisor.py          ← নতুন (Supervisor + routing prompt)
agent/workers/__init__.py    ← নতুন (Worker ক্লাস)
agent/workers/{research,automation,vision,memory}.py
```
`main.py`-এর `_build_tool_handlers()`-এর বদলে `supervisor.run(goal)` কল হবে।

### সুবিধা
- প্রতি কলে token ~৬০% কম, ভুল টুল বেছে নেওয়ার ঝুঁকি কম
- টুল সেট আলাদা হওয়ায় নিরাপত্তা সহজ (least-privilege)
- একাধিক কাজ একসাথে → দ্রুত সাড়া

---

## ডিজাইন ২ — ReAct + Reflection এজেন্ট
**"ভাবো → কোরো → দেখো → শিখো" (সীমাবদ্ধ সংখ্যক চক্র)**

### কেন দরকার
বর্তমান planner একবারেই পুরো পরিকল্পনা বানায় — মাঝপথে বাস্তবতা বদলালে (যেমন
ফাইল নেই, সাইট খোলে না) সেটি সামলাতে `error_handler` + `replan` লাগে। ReAct লুপ
**প্রতিটি পদক্ষেপের ফল দেখেই পরবর্তী পদক্ষেপ ঠিক করে** — বেশি নমনীয়, আর
`Reflection` ধাপ নিজের ভুল থেকে শেখে (একই ভুল বারবার না করে)।

### ডায়াগ্রাম

```mermaid
flowchart LR
    IN["লক্ষ্য (goal)"] --> T

    subgraph CYCLE ["ReAct চক্র (সর্বোচ্চ ৮ বার)"]
        T["💭 Thought<br/>এখন কী করা দরকার?"] --> AC["🎯 Action<br/>কোন টুল + আর্গুমেন্ট"]
        AC --> OB["👁️ Observation<br/>ToolResult: ok/fail + কারণ"]
        OB --> RF["🪞 Reflection<br/>কোন ভুল হলো? কী বদলাব?"]
        RF -->|"এখনো লক্ষ্য অসম্পূর্ণ"| T
    end

    AC -->|"HIGH risk"| SG["🛡️ safety.py<br/>confirm_token + ব্যবহারকারীর হ্যাঁ"]
    AC -->|"একই কল ৩×/পিং-পং"| LG["🚫 loop_guard<br/>চক্র ভেঙে রিপোর্ট"]
    AC -->|"timeout / 429"| RS["🔁 resilience<br/>শুধু retryable → ব্যাকঅফ"]

    RF -->|"confidence ≥ 0.8"| OK["✅ চূড়ান্ত উত্তর → কণ্ঠ"]
    RF -->|"confidence কম"| ASK["🙋 ব্যবহারকারীকে জিজ্ঞেস / replan"]
```

### কাজের ধারা
1. লক্ষ্য পাওয়া যায় → `Thought` (Gemini, ছোট context: শুধু লক্ষ্য + শেষ observation)।
2. `Action` → আগে `safety.classify()` + `loop_guard.check()`, তারপর `run_sync_tool()` (হার্ড timeout)।
3. `Observation` → `ToolResult` (ok/content/error_kind) সরাসরি পরবর্তী Thought-এ যায়।
4. `Reflection` → "আগের চেষ্টায় কী ভুল হয়েছিল, কী বদলাব" — **একই ভুল আর করবে না** এই নিয়ম।
5. আট চক্রের মধ্যে confidence ≥ 0.8 হলে উত্তর; না হলে ব্যবহারকারীকে জিজ্ঞেস বা `replan()`।

### কম্পোনেন্ট টেবিল
| কম্পোনেন্ট | দায়িত্ব | পুনর্ব্যবহার |
|:--|:--|:--|
| `ReactAgent` | চক্র নিয়ন্ত্রণ, state রক্ষা, confidence | নতুন |
| `Thought/Action` prompt | লক্ষ্য + observation থেকে পরবর্তী ধাপ | `planner.py`-এর prompt শৈলী |
| `LoopGuard` | একই/পিং-পং কল ব্লক | **বিদ্যমান** `loop_guard.py` |
| `run_sync_tool` | timeout + bounded retry | **বিদ্যমান** `resilience.py` |
| `safety.classify` + consent | HIGH risk দরজা | **বিদ্যমান** `safety.py` |
| `error_handler.analyze_error` | Reflection-কে "কোন ধরনের ব্যর্থতা" বলে | **বিদ্যমান** `error_handler.py` |

### যোগ করার স্থান
```
agent/react_agent.py    ← নতুন (ReactAgent class + REFLECT_PROMPT)
```
`planner/executor`-এর বিকল্প হিসেবে — **জটিল/অনিশ্চিত কাজে** ReAct, **সহজ নির্দিষ্ট কাজে**
বর্তমান planner চলতে পারে (দুইটি একসাথে, Supervisor কোনটি ব্যবহার করবে ঠিক করবে)।

### সুবিধা
- মাঝপথে পরিস্থিতি বদললে টিকে থাকে (বর্তমানে replan লাগত)
- Reflection দিয়ে ভুল আর না দোহাই দেয় — loop_guard-এর সাথে দ্বিতীয় স্তরের সুরক্ষা
- confidence কম হলে ব্যবহারকারীকে জানায়, ভুল জবাব দেয় না

---

## ডিজাইন ৩ — ইভেন্ট-চালিত স্বয়ংক্রিয় পর্যবেক্ষক এজেন্ট
**"কেউ ডাকলে নয় — নিজে থেকে খেয়াল রাখে, প্রয়োজনে কথা বলে"**

### কেন দরকার
প্রজেক্টে `guardian` (ব্যাটারি/RAM/CPU/ডিস্ক/তাপমাত্রা) ও `monitor` (ইমেইল, ইভেন্ট)
আলাদা টুল হিসেবে আছে — কিন্তু সেগুলো শুধু তখনই চলে যখন মডেল টুল ব্যবহার করে।
এই ডিজাইনটি একটি **সবসময় চালু ব্যাকগ্রাউন্ড এজেন্ট** তৈরি করে, যা ইভেন্ট দেখে
নিজে থেকে সিদ্ধান্ত নেয় ও কথা বলে — ইউজার কিছু না বললেও।

### ডায়াগ্রাম

```mermaid
flowchart LR
    subgraph SRC ["ইভেন্ট উৎস (বিদ্যমান মডিউল)"]
        E1["📊 SystemTick<br/>psutil: CPU/RAM/ব্যাটারি/ডিস্ক/তাপ"]
        E2["⏰ ScheduleDue<br/>reminder · calendar · task"]
        E3["🖥️ ScreenEvent<br/>active window · gesture"]
        E4["📁 FileEvent<br/>নতুন ফাইল · organize log"]
        E5["📧 InboxEvent<br/>monitor: নতুন ইমেইল"]
    end

    E1 --> BUS
    E2 --> BUS
    E3 --> BUS
    E4 --> BUS
    E5 --> BUS

    BUS["🚌 Event Bus<br/>asyncio.Queue + সোর্স-ভিত্তিক dedup"]
    BUS --> POL["⚖️ Policy Engine<br/>১. rules ম্যাচ? (threshold)<br/>২. cooldown / quiet-hours<br/>৩. priority র‍্যাঙ্ক"]

    POL -->|"স্বল্প গুরুতর"| P1["💬 কণ্ঠে সতর্কতা<br/>speak('ব্যাটারি ২০%...')"]
    POL -->|"মাঝারি"| P2["🔔 নোটিফিকেশন + UI লগ"]
    POL -->|"জরুরি"| P3["📋 task_queue → কাজ<br/>যেমন: ফাইল ব্যাকআপ শুরু"]
    POL -->|"HIGH risk স্বয়ংক্রিয় কাজ"| P4["🛡️ safety confirm<br/>ব্যবহারকারীর অনুমতি ছাড়া নয়"]

    P1 --> MEM["🧠 memory + logs<br/>কী ঘটল, কী বলা হলো"]
    P2 --> MEM
    P3 --> MEM
    P4 --> MEM
    MEM -.->|"ঘটনা ছাড়াও প্রসঙ্গ"| CHAT["🎙️ পরবর্তী কথোপকথনে<br/>প্রাসঙ্গিক তথ্য"]
```

### কাজের ধারা
1. বিদ্যমান `guardian.py` / `monitor.py` / `reminder.py` যা যা ইভেন্ট তৈরি করে, সেগুলো একটি
   কেন্দ্রীয় **Event Bus**-এ যোগ হয় (কোনো টুল-কল ছাড়া, শুধু queue-তে push)।
2. **Policy Engine** প্রতিটি ইভেন্ট যাচাই করে: নিয়ম মিলছে? cooldown পার হয়েছে?
   quiet-hours নয়? → তারপর priority অনুযায়ী কাজ ঠিক করে।
3. কাজ হয়: (ক) কণ্ঠে সতর্কতা, (খ) নোটিফিকেশন, (গ) `task_queue`-তে স্বয়ংক্রিয় কাজ,
   (ঘ) HIGH-risk হলে অবশ্যই `safety` consent।
4. প্রতিটি ঘটনা `memory`-তে লগ হয় → পরের কথোপকথনে প্রাসঙ্গিক হিসেবে কাজে লাগে
   ("স্যার, গতকাল আপনার ডিস্ক ৯০% ছিল, এখন কেমন আছে?")।

### কম্পোনেন্ট টেবিল
| কম্পোনেন্ট | দায়িত্ব | পুনর্ব্যবহার |
|:--|:--|:--|
| `EventBus` | ইভেন্ট সংগ্রহ + dedup | নতুন (ছোট, `queue.Queue`/asyncio) |
| `PolicyEngine` | নিয়ম, cooldown, quiet-hours, priority | নতুন (`config/agent_policies.json` থেকে পড়ে) |
| `EventAgent` | সিদ্ধান্ত → dispatch → লগ | নতুন |
| ইভেন্ট উৎস | system/screen/file/email/schedule | **বিদ্যমান** `actions/guardian.py`, `monitor.py`, `reminder.py` |
| `speak` / `notify` / `task_queue` | কাজ বাস্তবায়ন | **বিদ্যমান** |
| `memory_manager` | ঘটনা-লগ + প্রাসঙ্গিকতা | **বিদ্যমান** `memory/` |

### যোগ করার স্থান
```
agent/event_agent.py              ← নতুন (EventBus + PolicyEngine + EventAgent)
config/agent_policies.example.json← নতুন (নিয়ম/সীমা/quiet-hours কনফিগ)
```
`main.py` শুরুতে একটি ব্যাকগ্রাউন্ড থ্রেড/asyncio টাস্ক হিসেবে `EventAgent.run()` চালু করবে।

### সুবিধা
- ব্যবহারকারীকে জানানো দরকার ছাড়াই সমস্যা সমাধান (ব্যাটারি, ডিস্ক, তাপমাত্রা, রিমাইন্ডার)
- cooldown + quiet-hours থাকায় অ্যাপ "পাগলের মতো" কথা বলে না
- HIGH-risk কাজ নিজে থেকে কখনো করে না — সবসময় safety দরজা

---

## তুলনা ও কোনটা আগে যোগ করবেন

| বৈশিষ্ট্য | ১. Supervisor–Worker | ২. ReAct+Reflection | ৩. Event Guardian |
|:--|:--:|:--:|:--:|
| মূল উদ্দেশ্য | জটিল কাজ দ্রুত ও নিরাপদভাবে ভাগ | অনিশ্চিত কাজে নমনীয়তা | বিনা ডাকে সহায়তা |
| কতটুকু নতুন কোড | মাঝারি (~৩০০ লাইন) | ছোট (~১৫০ লাইন) | মাঝারি (~২৫০ লাইন) |
| ঝুঁকি/জটিলতা | কম (বিদ্যমান কোড পুনর্ব্যবহার) | কম | খুব কম (প্রধানত নিয়ম-কনফিগ) |
| সরাসরি সুবিধা | token খরচ ↓, ভুল ↓, দ্রুততা ↑ | ভুল থেকে শেখে, কম ভুল জবাব | সবসময় প্রসঙ্গিক সহায়তা |
| **প্রস্তাবিত অগ্রাধিকার** | **২য়** | **৩য়** | **১ম** ✅ |

**পরামর্শ:** প্রথমে **ডিজাইন ৩** যোগ করুন — বিদ্যমান guardian/monitor থেকে তৈরি হয়,
কোনো ভয়েস-লুপে ছাড়াই লাভ দেয়। তারপর **ডিজাইন ১** (দৈনন্দিন কাজের মান বাড়াবে),
সবার শেষে **ডিজাইন ২** (জটিল অনিশ্চিত কাজের জন্য planner-এর বিকল্প হিসেবে)।
তিনটিই `safety.py` + `loop_guard` + `task_queue`-কে অপরিবর্তিত রেখে তৈরি —
তাই একসাথে বা ধাপে ধাপে যেকোনোভাবে যোগ করা যাবে।
