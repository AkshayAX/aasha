import { Lang } from "../api/client";

const dict = {
  appTagline: { en: "Speak up for your street", kn: "ನಿಮ್ಮ ಬೀದಿಗಾಗಿ ಧ್ವನಿ ಎತ್ತಿ", hi: "अपनी गली के लिए आवाज़ उठाइए" },
  navSpeak: { en: "Speak", kn: "ಮಾತಾಡಿ", hi: "बोलें" },
  navMine: { en: "My issues", kn: "ನನ್ನ ದೂರುಗಳು", hi: "मेरी शिकायतें" },
  navMap: { en: "Map", kn: "ನಕ್ಷೆ", hi: "नक्शा" },
  navDash: { en: "Dashboard", kn: "ಡ್ಯಾಶ್‌ಬೋರ್ಡ್", hi: "डैशबोर्ड" },
  navMe: { en: "Profile", kn: "ಪ್ರೊಫೈಲ್", hi: "प्रोफ़ाइल" },
  tapToSpeak: { en: "Tap and speak", kn: "ಒತ್ತಿ ಮಾತನಾಡಿ", hi: "दबाकर बोलें" },
  listening: { en: "Listening… tap the mic to send", kn: "ಕೇಳುತ್ತಿದ್ದೇನೆ… ಕಳುಹಿಸಲು ಮೈಕ್ ಒತ್ತಿ", hi: "सुन रही हूँ… भेजने के लिए माइक दबाएँ" },
  thinking: { en: "Thinking…", kn: "ಯೋಚಿಸುತ್ತಿದ್ದೇನೆ…", hi: "सोच रही हूँ…" },
  typeInstead: { en: "Or type here…", kn: "ಅಥವಾ ಇಲ್ಲಿ ಬರೆಯಿರಿ…", hi: "या यहाँ लिखें…" },
  send: { en: "Send", kn: "ಕಳುಹಿಸಿ", hi: "भेजें" },
  greet: {
    en: "Namaskara! I'm Aasha. Tell me about a civic problem near you — a pothole, garbage, a broken streetlight — or ask about your complaints.",
    kn: "ನಮಸ್ಕಾರ! ನಾನು ಆಶಾ. ನಿಮ್ಮ ಹತ್ತಿರದ ಸಮಸ್ಯೆ ಬಗ್ಗೆ ತಿಳಿಸಿ — ರಸ್ತೆ ಗುಂಡಿ, ಕಸ, ಬೀದಿ ದೀಪ — ಅಥವಾ ನಿಮ್ಮ ದೂರುಗಳ ಬಗ್ಗೆ ಕೇಳಿ.", hi: "नमस्ते! मैं आशा हूँ। अपने आसपास की किसी समस्या के बारे में बताइए — गड्ढा, कचरा, खराब स्ट्रीट लाइट — या अपनी शिकायतों के बारे में पूछिए।"
  },
  tryHint: { en: "Try saying", kn: "ಹೀಗೆ ಹೇಳಿ ನೋಡಿ", hi: "ऐसे बोलकर देखें" },
  addPhoto: { en: "Add photo", kn: "ಫೋಟೋ ಸೇರಿಸಿ", hi: "फ़ोटो जोड़ें" },
  photoAdded: { en: "Photo added", kn: "ಫೋಟೋ ಸೇರಿಸಲಾಗಿದೆ", hi: "फ़ोटो जोड़ी गई" },
  locating: { en: "Finding your location…", kn: "ಸ್ಥಳ ಹುಡುಕುತ್ತಿದೆ…", hi: "स्थान खोज रहे हैं…" },
  locationOn: { en: "Location on", kn: "ಸ್ಥಳ ಲಭ್ಯ", hi: "स्थान चालू" },
  locationOff: { en: "Location off — tap to allow", kn: "ಸ್ಥಳ ಇಲ್ಲ — ಅನುಮತಿಸಲು ಒತ್ತಿ", hi: "स्थान बंद — अनुमति के लिए दबाएँ" },
  draftTitle: { en: "Review your complaint", kn: "ನಿಮ್ಮ ದೂರನ್ನು ಪರಿಶೀಲಿಸಿ", hi: "अपनी शिकायत जाँचें" },
  title: { en: "Title", kn: "ಶೀರ್ಷಿಕೆ", hi: "शीर्षक" },
  description: { en: "Description", kn: "ವಿವರಣೆ", hi: "विवरण" },
  category: { en: "Category", kn: "ವರ್ಗ", hi: "श्रेणी" },
  severity: { en: "Severity", kn: "ತೀವ್ರತೆ", hi: "गंभीरता" },
  location: { en: "Location (drag the pin to adjust)", kn: "ಸ್ಥಳ (ಪಿನ್ ಎಳೆದು ಸರಿಪಡಿಸಿ)", hi: "स्थान (पिन खींचकर ठीक करें)" },
  confirmPost: { en: "Confirm & post", kn: "ಖಚಿತಪಡಿಸಿ ಮತ್ತು ಪೋಸ್ಟ್ ಮಾಡಿ", hi: "पुष्टि करें और पोस्ट करें" },
  cancel: { en: "Cancel", kn: "ರದ್ದುಮಾಡಿ", hi: "रद्द करें" },
  yes: { en: "Yes", kn: "ಹೌದು", hi: "हाँ" },
  no: { en: "No", kn: "ಬೇಡ", hi: "नहीं" },
  open: { en: "Open", kn: "ತೆರೆದಿದೆ", hi: "खुली" },
  resolved: { en: "Resolved", kn: "ಪರಿಹರಿಸಲಾಗಿದೆ", hi: "हल" },
  withdrawn: { en: "Withdrawn", kn: "ಹಿಂಪಡೆಯಲಾಗಿದೆ", hi: "वापस ली गई" },
  reporters: { en: "reporters", kn: "ವರದಿಗಾರರು", hi: "रिपोर्टर" },
  changeNumber: { en: "Change number", kn: "ಸಂಖ್ಯೆ ಬದಲಿಸಿ", hi: "नंबर बदलें" },
  reporter: { en: "reporter", kn: "ವರದಿಗಾರ", hi: "रिपोर्टर" },
  highSeverity: { en: "High severity", kn: "ಹೆಚ್ಚು ತೀವ್ರ", hi: "अधिक गंभीर" },
  complaintNo: { en: "No.", kn: "ಸಂಖ್ಯೆ", hi: "क्रमांक" },
  ward: { en: "Ward", kn: "ವಾರ್ಡ್", hi: "वार्ड" },
  wards: { en: "Ward boundaries", kn: "ವಾರ್ಡ್ ಗಡಿಗಳು", hi: "वार्ड सीमाएँ" },
  openInWard: { en: "open complaints", kn: "ಬಾಕಿ ದೂರುಗಳು", hi: "लंबित शिकायतें" },
  wardUnknown: { en: "Ward not mapped here yet", kn: "ಇಲ್ಲಿ ವಾರ್ಡ್ ಮಾಹಿತಿ ಇನ್ನೂ ಇಲ್ಲ", hi: "यहाँ वार्ड की जानकारी अभी नहीं है" },
  markResolved: { en: "It's fixed", kn: "ಪರಿಹಾರವಾಗಿದೆ", hi: "ठीक हो गया" },
  markUnresolved: { en: "Not fixed", kn: "ಪರಿಹಾರವಾಗಿಲ್ಲ", hi: "ठीक नहीं हुआ" },
  onlyReporters: { en: "Only citizens who reported this issue can vote.", kn: "ವರದಿ ಮಾಡಿದವರು ಮಾತ್ರ ಮತ ನೀಡಬಹುದು.", hi: "केवल रिपोर्ट करने वाले नागरिक ही वोट कर सकते हैं।" },
  sameIssue: { en: "I see this too — add my report", kn: "ನಾನೂ ಇದನ್ನು ನೋಡಿದ್ದೇನೆ — ನನ್ನ ವರದಿ ಸೇರಿಸಿ", hi: "मैंने भी यह देखा — मेरी रिपोर्ट जोड़ें" },
  withdraw: { en: "Withdraw my report", kn: "ನನ್ನ ವರದಿ ಹಿಂಪಡೆಯಿರಿ", hi: "मेरी रिपोर्ट वापस लें" },
  timeline: { en: "History", kn: "ಇತಿಹಾಸ", hi: "इतिहास" },
  responsible: { en: "Who is responsible", kn: "ಯಾರ ಜವಾಬ್ದಾರಿ", hi: "कौन ज़िम्मेदार है" },
  empty: { en: "Nothing here yet.", kn: "ಇಲ್ಲಿ ಇನ್ನೂ ಏನೂ ಇಲ್ಲ.", hi: "अभी यहाँ कुछ नहीं है।" },
  login: { en: "Log in", kn: "ಲಾಗಿನ್", hi: "लॉग इन" },
  register: { en: "Sign up", kn: "ನೋಂದಣಿ", hi: "साइन अप" },
  logout: { en: "Log out", kn: "ಲಾಗ್ ಔಟ್", hi: "लॉग आउट" },
  phone: { en: "Mobile number", kn: "ಮೊಬೈಲ್ ಸಂಖ್ಯೆ", hi: "मोबाइल नंबर" },
  realName: { en: "Full name (private)", kn: "ಪೂರ್ಣ ಹೆಸರು (ಖಾಸಗಿ)", hi: "पूरा नाम (निजी)" },
  nickname: { en: "Nickname (shown publicly)", kn: "ಅಡ್ಡಹೆಸರು (ಸಾರ್ವಜನಿಕ)", hi: "उपनाम (सार्वजनिक)" },
  sendOtp: { en: "Send OTP", kn: "OTP ಕಳುಹಿಸಿ", hi: "OTP भेजें" },
  otp: { en: "Enter OTP", kn: "OTP ನಮೂದಿಸಿ", hi: "OTP दर्ज करें" },
  verify: { en: "Verify", kn: "ಪರಿಶೀಲಿಸಿ", hi: "सत्यापित करें" },
  reputation: { en: "Reputation", kn: "ಖ್ಯಾತಿ", hi: "प्रतिष्ठा" },
  voiceSettings: { en: "Voice settings", kn: "ಧ್ವನಿ ಸೆಟ್ಟಿಂಗ್‌ಗಳು", hi: "आवाज़ सेटिंग्स" },
  speechInput: { en: "Speech recognition engine", kn: "ಧ್ವನಿ ಗುರುತಿಸುವಿಕೆ", hi: "आवाज़ पहचान इंजन" },
  speechOutput: { en: "Voice reply engine", kn: "ಧ್ವನಿ ಉತ್ತರ", hi: "आवाज़ जवाब इंजन" },
  stopSpeaking: { en: "Stop", kn: "ನಿಲ್ಲಿಸಿ", hi: "रोकें" },
  speakingNow: {
    en: "Aasha is speaking… tap the mic or just start talking to interrupt",
    kn: "ಆಶಾ ಮಾತನಾಡುತ್ತಿದ್ದಾಳೆ… ಮಧ್ಯೆ ಮಾತನಾಡಲು ಮೈಕ್ ಒತ್ತಿ ಅಥವಾ ಮಾತನಾಡಲು ಶುರುಮಾಡಿ",
    hi: "आशा बोल रही है… बीच में बोलने के लिए माइक दबाएँ या बस बोलना शुरू करें",
  },
  bargeIn: { en: "Interrupt Aasha by talking", kn: "ಮಾತನಾಡಿ ಆಶಾಳನ್ನು ತಡೆಯಿರಿ", hi: "बोलकर आशा को बीच में रोकें" },
  autoSpeak: { en: "Read replies aloud", kn: "ಉತ್ತರಗಳನ್ನು ಓದಿ ಹೇಳು", hi: "जवाब बोलकर सुनाएँ" },
  language: { en: "Language", kn: "ಭಾಷೆ", hi: "भाषा" },
  leaderboard: { en: "Most active citizens", kn: "ಹೆಚ್ಚು ಸಕ್ರಿಯ ನಾಗರಿಕರು", hi: "सबसे सक्रिय नागरिक" },
  allStates: { en: "All of India", kn: "ಇಡೀ ಭಾರತ", hi: "पूरा भारत" },
  allDistricts: { en: "All districts", kn: "ಎಲ್ಲಾ ಜಿಲ್ಲೆಗಳು", hi: "सभी ज़िले" },
  allCategories: { en: "All categories", kn: "ಎಲ್ಲಾ ವರ್ಗಗಳು", hi: "सभी श्रेणियाँ" },
  reportedByMe: { en: "Reported by me", kn: "ನಾನು ವರದಿ ಮಾಡಿದವು", hi: "मेरे द्वारा दर्ज" },
  download: { en: "Download CSV", kn: "CSV ಡೌನ್‌ಲೋಡ್", hi: "CSV डाउनलोड" },
  allStatus: { en: "All", kn: "ಎಲ್ಲಾ", hi: "सभी" },
} as const;

export type Key = keyof typeof dict;
export const translate = (lang: Lang, key: Key): string =>
  (dict[key] as Record<string, string>)[lang] ?? dict[key].en;

export function timeAgo(iso: string, lang: Lang): string {
  const s = Math.max(1, (Date.now() - new Date(iso).getTime()) / 1000);
  // Intl handles every Indian locale the browser knows ("3 दिन पहले", "3 ದಿನಗಳ ಹಿಂದೆ"...).
  const rtf = new Intl.RelativeTimeFormat(`${lang}-IN`, { numeric: "auto" });
  const units: [number, Intl.RelativeTimeFormatUnit][] = [[86400 * 30, "month"], [86400, "day"], [3600, "hour"], [60, "minute"]];
  for (const [sec, unit] of units) if (s >= sec) return rtf.format(-Math.floor(s / sec), unit);
  return rtf.format(0, "second");
}
