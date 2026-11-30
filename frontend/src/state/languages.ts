// Mirrors services/common/aasha_common/languages.py. The live list comes from /api/agent/config;
// this copy lets the UI render before the backend is up.
export interface LanguageInfo {
  code: string;
  name: string;
  native: string;
  bcp47: string;
  tier: "full" | "ai";
}

export const LANGUAGES: LanguageInfo[] = [
  { code: "en", name: "English", native: "English", bcp47: "en-IN", tier: "full" },
  { code: "kn", name: "Kannada", native: "ಕನ್ನಡ", bcp47: "kn-IN", tier: "full" },
  { code: "hi", name: "Hindi", native: "हिन्दी", bcp47: "hi-IN", tier: "full" },
  { code: "ta", name: "Tamil", native: "தமிழ்", bcp47: "ta-IN", tier: "ai" },
  { code: "te", name: "Telugu", native: "తెలుగు", bcp47: "te-IN", tier: "ai" },
  { code: "ml", name: "Malayalam", native: "മലയാളം", bcp47: "ml-IN", tier: "ai" },
  { code: "mr", name: "Marathi", native: "मराठी", bcp47: "mr-IN", tier: "ai" },
  { code: "bn", name: "Bengali", native: "বাংলা", bcp47: "bn-IN", tier: "ai" },
  { code: "gu", name: "Gujarati", native: "ગુજરાતી", bcp47: "gu-IN", tier: "ai" },
  { code: "pa", name: "Punjabi", native: "ਪੰਜਾਬੀ", bcp47: "pa-IN", tier: "ai" },
  { code: "or", name: "Odia", native: "ଓଡ଼ିଆ", bcp47: "or-IN", tier: "ai" },
  { code: "ur", name: "Urdu", native: "اردو", bcp47: "ur-IN", tier: "ai" },
];

export const bcp47 = (code: string) => LANGUAGES.find((l) => l.code === code)?.bcp47 || "en-IN";
export const langInfo = (code: string) => LANGUAGES.find((l) => l.code === code) || LANGUAGES[0];
