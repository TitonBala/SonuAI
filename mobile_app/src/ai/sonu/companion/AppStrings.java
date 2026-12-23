package ai.sonu.companion;

import android.content.Context;
import android.content.SharedPreferences;

import java.util.HashMap;
import java.util.Map;

/**
 * Tri-Lingual Localization & Onboarding State Engine for the Sonu AI companion.
 * Supports English ("en"), Bengali ("bn"), and Hindi ("hi") with zero-restart live switching.
 */
public final class AppStrings {
    public static final String PREFS_NAME = "sonu_prefs";
    public static final String KEY_LANG = "app_lang";
    public static final String KEY_LANG_SELECTED = "lang_selected_v25";
    public static final String KEY_QR_PAIRED = "qr_paired_complete_v25";
    public static final String KEY_AGENT_MASTER_ON = "agent_master_on";

    private static final Map<String, String[]> DICT = new HashMap<>();

    static {
        // [0] = English ("en"), [1] = বাংলা ("bn"), [2] = हिन्दी ("hi")
        put("app_title",
                "SONU AI",
                "SONU AI",
                "SONU AI");

        // Step 1: Language Onboarding
        put("welcome_badge",
                "SONU AI · v" + BuildConfig.SONUAI_VERSION + " PRO",
                "SONU AI · v" + BuildConfig.SONUAI_VERSION + " PRO",
                "SONU AI · v" + BuildConfig.SONUAI_VERSION + " PRO");
        put("choose_lang_title",
                "Choose Your Language",
                "আপনার ভাষা নির্বাচন করুন",
                "अपनी भाषा चुनें");
        put("choose_lang_sub",
                "Select your preferred language · ভাষা বেছে নিন · अपनी पसंदीदा भाषा चुनें",
                "শুরু করার জন্য আপনার পছন্দের ভাষা বেছে নিন",
                "शुरू करने के लिए अपनी पसंदीदा भाषा चुनें");

        // Step 2: Mandatory QR Scanner Gate
        put("qr_gate_step",
                "STEP 2 OF 2 · REQUIRED TO UNLOCK",
                "ধাপ ২ / ২ · আনলক করতে QR স্ক্যান আবশ্যক",
                "चरण 2 / 2 · अनलॉक करने के लिए आवश्यक");
        put("qr_gate_title",
                "📷 Scan PC QR Code to Connect",
                "📷 পিসির QR কোড স্ক্যান করুন",
                "📷 पीसी का QR कोड स्कैन करें");
        put("qr_gate_sub",
                "Open Sonu AI on your PC -> Settings -> Apps -> Sonu Mobile Connect, and point your camera at the QR code.",
                "আপনার পিসিতে Sonu AI খুলে Settings -> Apps -> Sonu Mobile Connect-এ যান এবং ক্যামেরাটি QR কোডের দিকে ধরুন।",
                "अपने पीसी पर Sonu AI खोलें -> Settings -> Apps -> Sonu Mobile Connect पर जाएं और कैमरा QR कोड पर रखें।");
        put("qr_gate_locked_note",
                "🔒 App features remain locked until QR pairing is completed.",
                "🔒 QR কোড স্ক্যান সম্পন্ন না হওয়া পর্যন্ত অ্যাপের ভেতরের ফাংশন লক থাকবে।",
                "🔒 QR कोड स्कैन पूरा होने तक ऐप के सभी फ़ीचर लॉक रहेंगे।");
        put("qr_grant_cam_btn",
                "📷 Allow Camera to Scan QR",
                "📷 QR স্ক্যান করতে ক্যামেরা পারমিশন দিন",
                "📷 QR स्कैन के लिए कैमरा अनुमति दें");
        put("qr_flash_off",
                "🔦 Flashlight",
                "🔦 ফ্ল্যাশলাইট",
                "🔦 फ़्लैशलाइट");
        put("qr_flash_on",
                "🔦 Flash ON",
                "🔦 ফ্ল্যাশ চালু",
                "🔦 फ़्लैश चालू");
        put("qr_change_lang",
                "🌐 Language",
                "🌐 ভাষা পরিবর্তন",
                "🌐 भाषा बदलें");
        put("qr_close",
                "✕ Close",
                "✕ বন্ধ করুন",
                "✕ बंद करें");
        put("qr_cam_perm_needed",
                "Camera permission is required to scan the QR code.",
                "QR কোড স্ক্যান করার জন্য ক্যামেরা পারমিশন প্রয়োজন।",
                "QR कोड स्कैन करने के लिए कैमरा अनुमति आवश्यक है।");
        put("qr_pair_success",
                "✅ QR Verified! Unlocking Sonu AI Agent...",
                "✅ QR কোড যাচাই সম্পন্ন! Sonu AI Agent আনলক হচ্ছে...",
                "✅ QR सत्यापित! Sonu AI Agent अनलॉक हो रहा है...");
        put("qr_invalid",
                "Please scan a valid Sonu AI QR code from your PC.",
                "অনুগ্রহ করে আপনার পিসির সঠিক Sonu AI QR কোড স্ক্যান করুন।",
                "कृपया अपने पीसी से सही Sonu AI QR कोड स्कैन करें।");

        // Header & Master Power ON/OFF
        put("power_on",
                "● ON",
                "● চালু",
                "● चालू");
        put("power_off",
                "○ OFF",
                "○ বন্ধ",
                "○ बंद");
        put("sync_btn",
                "🔄",
                "🔄",
                "🔄");
        put("sync_toast",
                "Sync Connection",
                "নেটওয়ার্ক সিঙ্ক হচ্ছে (Wi-Fi LAN / 4G ক্লাউড)...",
                "नेटवर्क सिंक हो रहा है (Wi-Fi LAN / 4G क्लाउड)...");
        put("agent_off_banner",
                "○ Agent is currently OFF — Tap 'ON' at the top right to activate voice, vision & remote controls.",
                "○ এজেন্ট এখন বন্ধ আছে — ভয়েস, ভিশন ও সকল কন্ট্রোল চালু করতে উপরের 'চালু (ON)' বাটনে ট্যাপ করুন।",
                "○ एजेंट अभी बंद है — वॉइस, विज़न और सभी कंट्रोल चालू करने के लिए ऊपर 'चालू (ON)' बटन दबाएं।");
        put("agent_off_status",
                "🔴 Agent Master Power OFF (Standby)",
                "🔴 এজেন্ট সম্পূর্ণ বন্ধ আছে (স্ট্যান্ডবাই)",
                "🔴 एजेंट मास्टर पावर बंद है (स्टैंडबाय)");
        put("agent_turned_on",
                "⚡ Sonu AI Agent Activated",
                "⚡ Sonu AI Agent চালু হয়েছে",
                "⚡ Sonu AI Agent चालू हो गया है");
        put("agent_turned_off",
                "○ Sonu AI Agent Turned OFF (All streams stopped)",
                "○ Sonu AI Agent বন্ধ করা হয়েছে (সব স্ট্রিম বন্ধ)",
                "○ Sonu AI Agent बंद कर दिया गया (सभी स्ट्रीम बंद)");

        put("status_connected_prefix",
                "🟢 Connected: ",
                "🟢 সংযুক্ত: ",
                "🟢 कनेक्टेड: ");
        put("status_searching",
                "🟡 Connecting to PC... ",
                "🟡 পিসির সাথে যুক্ত হচ্ছে... ",
                "🟡 पीसी से कनेक्ट हो रहा है... ");
        put("route_wifi_lan",
                "Wi-Fi Direct",
                "Wi-Fi ডাইরেক্ট",
                "Wi-Fi डायरेक्ट");
        put("route_cloud_edge",
                "4G/5G Cloud Edge",
                "4G/5G ক্লাউড এজ",
                "4G/5G क्लाउड एज");
        put("audio_phone_speaker",
                "Phone Speaker",
                "ফোন স্পিকার",
                "फ़ोन स्पीकर");
        put("audio_bt_headset",
                "Bluetooth Headset",
                "ব্লুটুথ হেডসেট",
                "ब्लूटूथ हेडसेट");
        put("audio_wired_headset",
                "Wired Headphones",
                "তারযুক্ত হেডফোন",
                "वायर्ड हेडफ़ोन");

        // Website Header & Slide-Out Sidebar Navigation
        put("sidebar_title",
                "SONU AI",
                "SONU AI",
                "SONU AI");
        put("sidebar_sub",
                "v" + BuildConfig.SONUAI_VERSION + " · Full Mobile Assistant",
                "v" + BuildConfig.SONUAI_VERSION + " · সম্পূর্ণ মোবাইল অ্যাসিস্ট্যান্ট",
                "v" + BuildConfig.SONUAI_VERSION + " · पूर्ण मोबाइल असिस्टेंट");
        put("nav_live",
                "🎙  Live Voice & Chat",
                "🎙  লাইভ ভয়েস ও চ্যাট",
                "🎙  लाइव वॉइस और चैट");
        put("nav_vision",
                "📷  Camera & Screen Share",
                "📷  ক্যামেরা ও স্ক্রিন শেয়ার",
                "📷  कैमरा और स्क्रीन शेयर");
        put("nav_touch",
                "📱  Phone Control & Volume",
                "📱  ফোন কন্ট্রোল ও ভলিউম",
                "📱  फ़ोन कंट्रोल और वॉल्यूम");
        put("nav_remote",
                "🖥  Live PC Screen & Remote",
                "🖥  লাইভ পিসি স্ক্রিন ও রিমোট",
                "🖥  लाइव पीसी स्क्रीन और रिमोट");
        put("nav_files",
                "📂  File & Clipboard Drop",
                "📂  ফাইল ও ক্লিপবোর্ড",
                "📂  फ़ाइल और क्लिपबोर्ड");
        put("nav_customize",
                "⚙  Settings & Device Lock",
                "⚙  সেটিংস ও ডিভাইস লক",
                "⚙  सेटिंग्स और डिवाइस लॉक");

        // Eligible app control is payment-app filtered; foreground UI actions also require Usage Access.
        put("acc_card_title",
                "🤖 Eligible Phone Touch, Scroll & App Control (Payment Apps Blocked)",
                "🤖 পেমেন্ট অ্যাপ বাদে ফোনের টাচ, স্ক্রল ও অ্যাপ কন্ট্রোল",
                "🤖 भुगतान ऐपों को छोड़कर फ़ोन टच, स्क्रॉल और ऐप कंट्रोल");
        put("acc_status_on",
                "🟢 Eligible app controls are active — payment and financial apps stay blocked.",
                "🟢 অনুমোদিত অ্যাপ কন্ট্রোল চালু — পেমেন্ট ও আর্থিক অ্যাপ ব্লক থাকবে।",
                "🟢 योग्य ऐप कंट्रोल चालू — भुगतान और वित्तीय ऐप ब्लॉक रहेंगे।");
        put("acc_status_off",
                "🟡 Phone app controls are unavailable until setup; payment and financial apps are always excluded.",
                "🟡 সেটআপ না হওয়া পর্যন্ত ফোন অ্যাপ কন্ট্রোল বন্ধ; পেমেন্ট ও আর্থিক অ্যাপ সবসময় বাদ।",
                "🟡 सेटअप तक फ़ोन ऐप कंट्रोल उपलब्ध नहीं; भुगतान और वित्तीय ऐप हमेशा बाहर रहेंगे।");
        put("acc_desc",
                "On Android 13–15 (Realme / Xiaomi / Samsung), if 'SONU AI' looks greyed out in Accessibility:\n1. Tap 'Allow Restricted Settings (App Info)' below -> tap ⋮ at top-right -> 'Allow restricted settings'.\n2. Then tap 'Enable SONU AI Accessibility' and switch it ON.",
                "Android 13–15 ফোনে Accessibility অপশনটি ধূসর (Grey) থাকলে:\n১. নিচের 'Allow Restricted Settings (App Info)' বাটনে ট্যাপ করে উপরের ডানদিকের ⋮ মেনু থেকে 'Allow restricted settings' চালু করুন।\n২. এরপর 'Enable SONU AI Accessibility'-তে গিয়ে SONU AI চালু করুন।",
                "Android 13–15 पर यदि Accessibility विकल्प धुंधला (Grey) दिखे:\n1. नीचे 'Allow Restricted Settings (App Info)' दबाएं -> ऊपर दाईं ओर ⋮ मेनू से 'Allow restricted settings' चालू करें।\n2. फिर 'Enable SONU AI Accessibility' दबाकर SONU AI चालू करें।");
        put("acc_enable_btn",
                "⚡ 1. Enable SONU AI Accessibility",
                "⚡ ১. SONU AI অ্যাক্সেসিবিলিটি চালু করুন",
                "⚡ 1. SONU AI एक्सेसिबिलिटी चालू करें");
        put("acc_restricted_btn",
                "🔓 2. Allow Restricted Settings (App Info)",
                "🔓 ২. Restricted Settings অনুমতি দিন (App Info)",
                "🔓 2. Restricted Settings अनुमति दें (App Info)");
        put("acc_overlay_btn",
                "🪟 3. Allow Background App Launch (Overlay)",
                "🪟 ৩. ব্যাকগ্রাউন্ড অ্যাপ ওপেন অনুমতি দিন",
                "🪟 3. बैकग्राउंड ऐप लॉन्च अनुमति दें");
        put("acc_overlay_ok",
                "✅ Background App Launch Allowed",
                "✅ ব্যাকগ্রাউন্ড অ্যাপ ওপেন চালু আছে",
                "✅ बैकग्राउंड ऐप लॉन्च चालू है");
        put("acc_home_banner_btn",
                "⚡ Enable Phone Touch & Scroll Control ->",
                "⚡ ফোনের টাচ ও স্ক্রল কন্ট্রোল চালু করুন ->",
                "⚡ फ़ोन टच और स्क्रॉल कंट्रोल चालू करें ->");
        put("device_locked_status",
                "🔒 PC Locked to Another Device (",
                "🔒 পিসি অন্য ডিভাইসের সাথে লক করা (",
                "🔒 पीसी किसी अन्य डिवाइस से लॉक है (");
        put("unbind_done_toast",
                "🔓 Unbound from PC & reset local pairing.",
                "🔓 পিসি থেকে আনলক ও পেয়ারিং রিসেট হয়েছে।",
                "🔓 पीसी से अनलॉक और पेयरिंग रीसेट हो गया।");

        // Legacy Bottom Bar Keys (retained for safety)
        put("tab_live",
                "🎙️ Live",
                "🎙️ লাইভ",
                "🎙️ लाइव");
        put("tab_vision",
                "📷 Vision",
                "📷 ভিশন",
                "📷 विज़न");
        put("tab_remote",
                "💻 Remote",
                "💻 রিমোট",
                "💻 रिमोट");
        put("tab_files",
                "📂 Files",
                "📂 ফাইল",
                "📂 फ़ाइलें");
        put("tab_customize",
                "⚙️ Customize",
                "⚙️ কাস্টমাইজ",
                "⚙️ कस्टमाइज़");

        // Tab 0: Live Voice & Chat
        put("voice_card_title",
                "🎙️ Smooth HD Voice & Headphone Studio",
                "🎙️ স্মুথ HD ভয়েস ও হেডফোন স্টুডিও",
                "🎙️ स्मूद HD वॉइस और हेडफ़ोन स्टूडियो");
        put("voice_card_hint_hf",
                "Zero-Stutter Adaptive Engine · Speak on Phone/Headset -> Replies play ONLY on Phone/Headset.",
                "জিরো-স্টাটার ভয়েস ইঞ্জিন · ফোনে কথা বললে উত্তর শুধু ফোনেই শোনা যাবে, পিসিতে নয়।",
                "ज़ीरो-स्टटर वॉइस इंजन · फ़ोन पर बोलने पर जवाब सिर्फ़ फ़ोन/हेडसेट पर सुनाई देगा।");
        put("voice_card_hint_ptt",
                "Push-to-Talk Mode Active · Hold the Mic button while speaking, release to listen.",
                "পুশ-টু-টক মোড চালু · কথা বলার সময় মাইক বাটন চেপে ধরে রাখুন, ছেড়ে দিলে উত্তর শুনবেন।",
                "पुश-टू-टॉक मोड चालू · बोलते समय माइक बटन दबाए रखें, सुनने के लिए छोड़ें।");
        put("mic_on",
                "🎙️ Mic LIVE",
                "🎙️ মাইক চালু",
                "🎙️ माइक चालू");
        put("mic_off",
                "🎙️ Mic OFF",
                "🎙️ মাইক বন্ধ",
                "🎙️ माइक बंद");
        put("mic_ptt_hold",
                "🎙️ Hold to Speak",
                "🎙️ চেপে কথা বলুন",
                "🎙️ दबाकर बोलें");
        put("mic_ptt_talking",
                "🎙️ Speaking...",
                "🎙️ কথা বলছেন...",
                "🎙️ बोल रहे हैं...");
        put("spk_on",
                "🔊 Voice Reply ON",
                "🔊 ভয়েস উত্তর চালু",
                "🔊 वॉइस जवाब चालू");
        put("spk_off",
                "🔊 Voice Reply OFF",
                "🔊 ভয়েস উত্তর বন্ধ",
                "🔊 वॉइस जवाब बंद");
        put("qa_title",
                "⚡ Instant Quick Actions",
                "⚡ কুইক অ্যাকশন শর্টকাট",
                "⚡ क्विक एक्शन शॉर्टकट");
        put("chat_title",
                "💬 Live Agent Command & Chat",
                "💬 লাইভ এজেন্ট চ্যাট ও কমান্ড",
                "💬 लाइव एजेंट चैट और कमांड");
        put("chat_welcome",
                "✨ Type or speak any command in English, বাংলা, or हिन्दी...",
                "✨ বাংলা, হিন্দি বা ইংরেজিতে যেকোনো কাজ বা প্রশ্ন লিখুন...",
                "✨ हिन्दी, बांग्ला या अंग्रेज़ी में कोई भी कमांड या सवाल लिखें...");
        put("chat_hint",
                "Ask Sonu AI Agent anything...",
                "সোনুকে যেকোনো নির্দেশ দিন...",
                "सोनू एआई एजेंट से कुछ भी कहें...");
        put("send_btn",
                "Send ➤",
                "পাঠান ➤",
                "भेजें ➤");
        put("chat_you",
                "🧑 You: ",
                "🧑 আপনি: ",
                "🧑 आप: ");
        put("chat_sent_ok",
                "🤖 Sonu AI Agent received your command ✓",
                "🤖 সোনু আপনার কমান্ড গ্রহণ করেছে ✓",
                "🤖 सोनू ने आपका कमांड प्राप्त कर लिया ✓");
        put("chat_sent_fail",
                "⚠️ PC unreachable — tap 🔄 Sync or check PC connection.",
                "⚠️ পিসির সাথে সংযোগ পাওয়া যাচ্ছে না — 🔄 সিঙ্ক চাপুন।",
                "⚠️ पीसी से संपर्क नहीं हो पाया — 🔄 सिंक दबाएं।");

        // Tab 1: Vision & Pairing
        put("vis_card_title",
                "👁️ Live Camera Vision & Screen Share",
                "👁️ লাইভ ক্যামেরা ভিশন ও স্ক্রিন শেয়ার",
                "👁️ लाइव कैमरा विज़न और स्क्रीन शेयर");
        put("cam_back",
                "📷 Back Camera",
                "📷 ব্যাক ক্যামেরা",
                "📷 बैक कैमरा");
        put("cam_back_live",
                "📷 Back Cam LIVE",
                "📷 ব্যাক ক্যামেরা চালু",
                "📷 बैक कैमरा चालू");
        put("cam_front",
                "🤳 Front Camera",
                "🤳 ফ্রন্ট ক্যামেরা",
                "🤳 फ्रंट कैमरा");
        put("cam_front_live",
                "🤳 Front Cam LIVE",
                "🤳 ফ্রন্ট ক্যামেরা চালু",
                "🤳 फ्रंट कैमरा चालू");
        put("screen_share_start",
                "📱 Share Live Phone Screen with Sonu AI",
                "📱 ফোনের লাইভ স্ক্রিন শেয়ার করুন",
                "📱 फ़ोन की लाइव स्क्रीन शेयर करें");
        put("screen_share_stop",
                "📱 Screen Share LIVE (Tap to Stop)",
                "📱 স্ক্রিন শেয়ার চলছে (থামাতে ট্যাপ করুন)",
                "📱 स्क्रीन शेयर चालू (रोकने के लिए टैप करें)");
        put("qr_rescan_title",
                "🔗 Switch PC or Re-Scan QR Code",
                "🔗 অন্য পিসিতে যুক্ত করুন / পুনরায় QR স্ক্যান",
                "🔗 नया पीसी जोड़ें या दोबारा QR स्कैन करें");
        put("qr_rescan_btn",
                "📷 Scan PC QR Code",
                "📷 পিসির QR কোড স্ক্যান করুন",
                "📷 पीसी QR कोड स्कैन करें");
        put("qr_paste_btn",
                "📋 Paste Link",
                "📋 লিংক পেস্ট",
                "📋 लिंक पेस्ट");
        put("qr_connect_btn",
                "🔗 Connect",
                "🔗 সংযুক্ত করুন",
                "🔗 कनेक्ट करें");

        // Tab 2: Wireless Remote
        put("pad_title",
                "🖱️ Pro Wireless PC Trackpad",
                "🖱️ ওয়্যারলেস পিসি ট্র্যাকপ্যাড",
                "🖱️ वायरलेस पीसी ट्रैकपैड");
        put("pad_hint",
                "👆 Slide finger to move PC cursor\nTap = Left Click · Double Tap = Open",
                "👆 আঙুল ঘুরিয়ে পিসির মাউস চালান\nট্যাপ = লেফট ক্লিক",
                "👆 उंगली घुमाकर पीसी माउस चलाएं\nटैप = लेफ़्ट क्लिक");
        put("left_click",
                "Left Click",
                "লেফট ক্লিক",
                "लेफ़्ट क्लिक");
        put("right_click",
                "Right Click",
                "রাইট ক্লিক",
                "राइट क्लिक");
        put("scroll_up",
                "🔼 Scroll Up",
                "🔼 উপরে স্ক্রল",
                "🔼 ऊपर स्क्रॉल");
        put("scroll_down",
                "🔽 Scroll Down",
                "🔽 নিচে স্ক্রল",
                "🔽 नीचे स्क्रॉल");
        put("media_title",
                "🎵 PC Media & Volume Deck",
                "🎵 পিসি মিডিয়া ও ভলিউম কন্ট্রোল",
                "🎵 पीसी मीडिया और वॉल्यूम कंट्रोल");
        put("play_pause",
                "⏯ Play / Pause",
                "⏯ প্লে / পজ",
                "⏯ प्ले / पॉज़");
        put("mute_pc",
                "🔇 Mute PC",
                "🔇 পিসি মিউট",
                "🔇 पीसी म्यूट");
        put("vol_down",
                "🔉 PC Vol -",
                "🔉 ভলিউম -",
                "🔉 वॉल्यूम -");
        put("vol_up",
                "🔊 PC Vol +",
                "🔊 ভলিউম +",
                "🔊 वॉल्यूम +");

        // Tab 3: Files, Clipboard & OTA
        put("file_title",
                "📂 Instant File Drop (Phone -> PC)",
                "📂 ইনস্ট্যান্ট ফাইল ড্রপ (ফোন -> পিসি)",
                "📂 इंस्टेंट फ़ाइल ड्रॉप (फ़ोन -> पीसी)");
        put("file_pick_btn",
                "📤 Select Photo / Video / Document & Send",
                "📤 ছবি / ভিডিও / ফাইল পিসিতে পাঠান",
                "📤 फ़ोटो / वीडियो / फ़ाइल पीसी पर भेजें");
        put("file_sub",
                "Saved directly to Downloads/Sonu_Mobile_Drops on your PC.",
                "পিসির Downloads/Sonu_Mobile_Drops ফোল্ডারে সরাসরি সেভ হবে।",
                "सीधे आपके पीसी के Downloads/Sonu_Mobile_Drops फ़ोल्डर में सेव होगा।");
        put("cb_title",
                "📋 Two-Way Clipboard Sync",
                "📋 টু-ওয়ে ক্লিপবোর্ড সিঙ্ক",
                "📋 टू-वे क्लिपबोर्ड सिंक");
        put("cb_push",
                "📤 Phone -> PC",
                "📤 ফোন -> পিসি",
                "📤 फ़ोन -> पीसी");
        put("cb_pull",
                "📥 PC -> Phone",
                "📥 পিসি -> ফোন",
                "📥 पीसी -> फ़ोन");
        put("ota_title",
                "🔄 One-Tap OTA App Update",
                "🔄 ওয়ান-ট্যাপ অ্যাপ আপডেট (OTA)",
                "🔄 वन-टैप ऐप अपडेट (OTA)");
        put("ota_desc",
                "Download & install the latest Sonu AI Agent build directly from your paired PC.",
                "আনইনস্টল ছাড়াই সরাসরি আপনার পিসি থেকে সর্বশেষ আপডেট ইনস্টল করুন।",
                "बिना अनइंस्टॉल किए सीधे अपने पीसी से नवीनतम अपडेट इंस्टॉल करें।");
        put("ota_btn",
                "⬇️ Update App from PC",
                "⬇️ পিসি থেকে আপডেট করুন",
                "⬇️ पीसी से ऐप अपडेट करें");

        // Tab 4: Pro Customization Studio & Shield
        put("cust_lang_title",
                "🌐 1 · App Language (ভাষা · भाषा)",
                "🌐 ১ · অ্যাপের ভাষা (Language · भाषा)",
                "🌐 1 · ऐप की भाषा (Language · ভাষা)");
        put("cust_audio_title",
                "🎙️ 2 · Pro Voice & Audio Customization",
                "🎙️ ২ · প্রো ভয়েস ও অডিও কাস্টমাইজেশন",
                "🎙️ 2 · प्रो वॉइस और ऑडियो कस्टमाइज़ेशन");
        put("cust_voice_mode",
                "Voice Input Mode",
                "ভয়েস ইনপুট মোড",
                "वॉइस इनपुट मोड");
        put("mode_hf",
                "Hands-Free",
                "হ্যান্ডস-ফ্রি",
                "हैंड्स-फ़्री");
        put("mode_ptt",
                "Push-to-Talk",
                "পুশ-টু-টক",
                "पुश-टू-टॉक");
        put("cust_jitter",
                "Network Voice Stability (4G / Wi-Fi Jitter)",
                "নেটওয়ার্ক ভয়েস স্ট্যাবিলিটি (4G / Wi-Fi বাফার)",
                "नेटवर्क वॉइस स्थिरता (4G / Wi-Fi बफ़र)");
        put("jit_auto",
                "Auto Smart",
                "অটো স্মার্ট",
                "ऑटो स्मार्ट");
        put("jit_low",
                "Fast Wi-Fi",
                "ফাস্ট Wi-Fi",
                "फ़ास्ट Wi-Fi");
        put("jit_smooth",
                "Ultra Smooth 4G",
                "আল্ট্রা স্মুথ 4G",
                "अल्ट्रा स्मूद 4G");
        put("cust_mic_boost",
                "Microphone Clarity Boost",
                "মাইক্রোফোন ভলিউম বুস্ট",
                "माइक्रोफ़ोन क्लैरिटी बूस्ट");
        put("boost_std",
                "1.0x Normal",
                "১.০x সাধারণ",
                "1.0x सामान्य");
        put("boost_clear",
                "1.6x Clear",
                "১.৬x ক্লিয়ার",
                "1.6x क्लियर");
        put("boost_max",
                "2.0x Loud",
                "২.০x লাউড",
                "2.0x लाउड");
        put("cust_out_target",
                "Audio Output Target",
                "অডিও আউটপুট ডিভাইস",
                "ऑडियो आउटपुट डिवाइस");
        put("out_auto",
                "Auto",
                "অটো",
                "ऑटो");
        put("out_bt",
                "Bluetooth",
                "ব্লুটুথ",
                "ब्लूटूथ");
        put("out_wired",
                "Wired",
                "ইয়ারফোন",
                "वायर्ड");
        put("out_spk",
                "Speaker",
                "স্পিকার",
                "स्पीकर");

        put("cust_ux_title",
                "✨ 3 · Vision, Trackpad & Smart Behavior",
                "✨ ৩ · ভিশন, ট্র্যাকপ্যাড ও স্মার্ট সেটিংস",
                "✨ 3 · विज़न, ट्रैकपैड और स्मार्ट सेटिंग्स");
        put("cust_vis_q",
                "Camera & Screen Stream Quality",
                "ক্যামেরা ও স্ক্রিন স্ট্রিম কোয়ালিটি",
                "कैमरा और स्क्रीन स्ट्रीम क्वालिटी");
        put("vq_saver",
                "4G Saver",
                "4G সেভার",
                "4G सेवर");
        put("vq_bal",
                "Balanced",
                "ব্যালেন্সড",
                "बैलेंस्ड");
        put("vq_hd",
                "HD Wi-Fi",
                "HD কোয়ালিটি",
                "HD क्वालिटी");
        put("cust_pad_spd",
                "Trackpad Cursor Speed",
                "ট্র্যাকপ্যাড কার্সর স্পিড",
                "ट्रैकपैड कर्सर स्पीड");
        put("spd_slow",
                "Precision",
                "নিখুঁত",
                "सटीक");
        put("spd_med",
                "Standard",
                "স্ট্যান্ডার্ড",
                "स्टैंडर्ड");
        put("spd_fast",
                "Turbo",
                "ফাস্ট",
                "फ़ास्ट");

        put("toggle_haptic",
                "📳 Tactile Haptic Feedback",
                "📳 ভাইব্রেশন হ্যাপটিক ফিডব্যাক",
                "📳 वाइब्रेशन हैप्टिक फ़ीडबैक");
        put("toggle_keep_awake",
                "🔆 Keep Screen Awake While Active",
                "🔆 কথা বলার সময় স্ক্রিন চালু রাখুন",
                "🔆 बात करते समय स्क्रीन चालू रखें");
        put("toggle_auto_voice",
                "🎙️ Auto-Enable Voice Reply on Connect",
                "🎙️ কানেক্ট হলেই অটো ভয়েস রিপ্লাই চালু",
                "🎙️ कनेक्ट होते ही वॉइस रिप्लाई चालू करें");

        put("cust_shortcut_title",
                "⚡ 4 · Custom Quick-Action Builder",
                "⚡ ৪ · নিজের কাস্টম কুইক-অ্যাকশন তৈরি করুন",
                "⚡ 4 · कस्टम क्विक-एक्शन बनाएं");
        put("cust_sc_name_hint",
                "Button Title (e.g. Open YouTube)",
                "বাটনের নাম (যেমন: ইউটিউব খোলো)",
                "बटन का नाम (जैसे: यूट्यूब खोलो)");
        put("cust_sc_cmd_hint",
                "Voice/Chat Command for Sonu AI...",
                "সোনুর জন্য পূর্ণ কমান্ড লিখুন...",
                "सोनू के लिए पूरा कमांड लिखें...");
        put("cust_sc_add_btn",
                "➕ Add Shortcut",
                "➕ শর্টকাট যোগ করুন",
                "➕ शॉर्टकट जोड़ें");
        put("cust_sc_clear_btn",
                "🗑️ Reset Custom",
                "🗑️ রিসেট করুন",
                "🗑️ रीसेट करें");
        put("cust_sc_added",
                "✅ Custom Quick-Action added to Live tab!",
                "✅ নতুন কুইক-অ্যাকশন লাইভ ট্যাবে যুক্ত হয়েছে!",
                "✅ नया क्विक-एक्शन लाइव टैब में जुड़ गया!");

        put("cust_shield_title",
                "🛡️ 5 · System Permissions & Pairing Reset",
                "🛡️ ৫ · সিস্টেম পারমিশন ও পেয়ারিং রিসেট",
                "🛡️ 5 · सिस्टम अनुमति और पेयरिंग रीसेट");
        put("btn_bat_ok",
                "✅ Battery Unrestricted Active",
                "✅ ব্যাটারি আনরেস্ট্রিক্টেড চালু আছে",
                "✅ बैटरी अनरेस्ट्रिक्टेड सक्रिय है");
        put("btn_bat_open",
                "🛡️ Enable Unrestricted Battery Mode",
                "🛡️ আনরেস্ট্রিক্টেড ব্যাটারি মোড চালু করুন",
                "🛡️ अनरेस्ट्रिक्टेड बैटरी मोड चालू करें");
        put("btn_grant_perms",
                "✅ Grant Mic, Camera & Bluetooth Permissions",
                "✅ মাইক, ক্যামেরা ও ব্লুটুথ পারমিশন দিন",
                "✅ माइक, कैमरा और ब्लूटूथ अनुमति दें");
        put("btn_unpair_reset",
                "🔄 Unpair PC & Lock to QR Scanner",
                "🔄 পিসি আনপেয়ার করুন ও নতুন QR স্ক্যান করুন",
                "🔄 पीसी अनपेयर करें और नया QR स्कैन करें");

        // Foreground Notification strings
        put("notif_ready",
                "Sonu AI Agent Ready",
                "Sonu AI Agent প্রস্তুত",
                "Sonu AI Agent तैयार है");
        put("notif_voice_live",
                "Live HD Voice Active",
                "লাইভ HD ভয়েস চালু আছে",
                "लाइव HD वॉइस चालू है");
        put("notif_connected",
                "Connected to PC",
                "পিসির সাথে সংযুক্ত",
                "पीसी से कनेक्टेड");
    }

    private AppStrings() {}

    private static void put(String key, String en, String bn, String hi) {
        DICT.put(key, new String[]{en, bn, hi});
    }

    public static String getLang(Context ctx) {
        SharedPreferences sp = ctx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
        String l = sp.getString(KEY_LANG, "en");
        if ("bn".equals(l) || "hi".equals(l)) return l;
        return "en";
    }

    public static void setLang(Context ctx, String lang) {
        String clean = ("bn".equals(lang) || "hi".equals(lang)) ? lang : "en";
        ctx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
                .edit()
                .putString(KEY_LANG, clean)
                .putBoolean(KEY_LANG_SELECTED, true)
                .apply();
    }

    public static boolean isLanguageSelected(Context ctx) {
        return ctx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
                .getBoolean(KEY_LANG_SELECTED, false);
    }

    public static boolean isQrPairingCompleted(Context ctx) {
        return ctx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
                .getBoolean(KEY_QR_PAIRED, false);
    }

    public static void setQrPairingCompleted(Context ctx, boolean done) {
        ctx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
                .edit()
                .putBoolean(KEY_QR_PAIRED, done)
                .apply();
    }

    public static boolean isAgentMasterOn(Context ctx) {
        return ctx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
                .getBoolean(KEY_AGENT_MASTER_ON, true);
    }

    public static void setAgentMasterOn(Context ctx, boolean enabled) {
        ctx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
                .edit()
                .putBoolean(KEY_AGENT_MASTER_ON, enabled)
                .apply();
    }

    public static String t(Context ctx, String key) {
        String[] vals = DICT.get(key);
        if (vals == null) return key;
        String lang = getLang(ctx);
        if ("bn".equals(lang)) return vals[1];
        if ("hi".equals(lang)) return vals[2];
        return vals[0];
    }
}
