"""Conversational reply templates (English, Kannada, Hindi).

Written to be *heard*, not read: no "Category:" labels, no slashes, numbers as words, complaint
numbers instead of codes, singular/plural handled, and a short follow-up question where a person
would ask one. Languages without templates (tier "ai") get the English reply translated by the LLM
in the graph's `localize` step, or English when no LLM is configured.
"""

import re

T = {
    "draft_ready": {
        "en": "Got it: {desc}. {nearby} Shall I post it? Say yes, or tell me what to change.",
        "kn": "ಸರಿ, {desc} ಎಂದು ಅರ್ಥಮಾಡಿಕೊಂಡೆ. {nearby} ಇದನ್ನು ಪೋಸ್ಟ್ ಮಾಡಲೇ? 'ಹೌದು' ಎನ್ನಿ, ಅಥವಾ ಏನು ಬದಲಾಯಿಸಬೇಕು ಹೇಳಿ.",
        "hi": "समझ गई: {desc}। {nearby} क्या मैं इसे पोस्ट कर दूँ? 'हाँ' कहिए, या बताइए क्या बदलना है।",
    },
    "draft_updated": {
        "en": "Okay, updated: {desc}. Shall I post it now?",
        "kn": "ಸರಿ, ಬದಲಾಯಿಸಿದ್ದೇನೆ: {desc}. ಈಗ ಪೋಸ್ಟ್ ಮಾಡಲೇ?",
        "hi": "ठीक है, बदल दिया: {desc}। अब पोस्ट कर दूँ?",
    },
    "nearby_hint": {
        "en": "By the way, a similar complaint already exists close by. If it's the same one, I'll add your voice to it.",
        "kn": "ಹತ್ತಿರದಲ್ಲೇ ಇಂಥದ್ದೇ ದೂರು ಈಗಾಗಲೇ ಇದೆ. ಅದೇ ಆಗಿದ್ದರೆ ನಿಮ್ಮ ಧ್ವನಿಯನ್ನು ಅದಕ್ಕೆ ಸೇರಿಸುತ್ತೇನೆ.",
        "hi": "वैसे, पास में ऐसी ही एक शिकायत पहले से है। अगर यह वही है, तो आपकी आवाज़ उसमें जोड़ दूँगी।",
    },
    "need_location": {
        "en": "I just need to know where this is. Please allow location access or tap the spot on the map, then say yes.",
        "kn": "ಇದು ಎಲ್ಲಿದೆ ಎಂದು ಮಾತ್ರ ತಿಳಿಯಬೇಕು. ಸ್ಥಳ ಅನುಮತಿ ನೀಡಿ ಅಥವಾ ನಕ್ಷೆಯಲ್ಲಿ ಜಾಗವನ್ನು ಒತ್ತಿ, ನಂತರ 'ಹೌದು' ಎನ್ನಿ.",
        "hi": "बस यह बताइए कि यह कहाँ है। लोकेशन की अनुमति दें या नक्शे पर जगह चुनें, फिर 'हाँ' कहिए।",
    },
    "posted_new": {
        "en": "Done! It's posted as complaint number {num}. Neighbours who see it can add their voice too.",
        "kn": "ಆಯ್ತು! ನಿಮ್ಮ ದೂರು ಸಂಖ್ಯೆ {num} ಆಗಿ ಪೋಸ್ಟ್ ಆಗಿದೆ. ಅಕ್ಕಪಕ್ಕದವರೂ ಇದಕ್ಕೆ ತಮ್ಮ ಧ್ವನಿ ಸೇರಿಸಬಹುದು.",
        "hi": "हो गया! आपकी शिकायत नंबर {num} के रूप में दर्ज हो गई है। आसपास के लोग भी इसमें अपनी आवाज़ जोड़ सकते हैं।",
    },
    "posted_merged": {
        "en": "Someone had already reported this same problem here, so I've added your voice to it. {people} reported it now, which gives it more weight.",
        "kn": "ಇದೇ ಸಮಸ್ಯೆಯನ್ನು ಇಲ್ಲಿ ಈಗಾಗಲೇ ಯಾರೋ ವರದಿ ಮಾಡಿದ್ದಾರೆ, ಹಾಗಾಗಿ ನಿಮ್ಮ ಧ್ವನಿಯನ್ನು ಅದಕ್ಕೆ ಸೇರಿಸಿದ್ದೇನೆ. ಈಗ {people} ವರದಿ ಮಾಡಿದ್ದಾರೆ.",
        "hi": "यही समस्या यहाँ पहले से दर्ज थी, इसलिए मैंने आपकी आवाज़ उसमें जोड़ दी है। अब {people} इसे दर्ज कर चुके हैं।",
    },
    "posted_reopened": {
        "en": "This one had been marked as fixed, but since you're still seeing it, I've reopened it.",
        "kn": "ಇದು ಸರಿಯಾಗಿದೆ ಎಂದು ಗುರುತಿಸಲಾಗಿತ್ತು, ಆದರೆ ನೀವು ಇನ್ನೂ ನೋಡುತ್ತಿರುವುದರಿಂದ ಮತ್ತೆ ತೆರೆದಿದ್ದೇನೆ.",
        "hi": "इसे ठीक माना गया था, लेकिन आप इसे अब भी देख रहे हैं, इसलिए मैंने इसे फिर से खोल दिया है।",
    },
    "own_duplicate": {
        "en": "You've already reported {desc}, complaint number {num}, and it's still open. Has it been fixed? "
              "If so, say 'yes, it's fixed'. If this is a different problem, say 'new complaint'.",
        "kn": "{desc} ಬಗ್ಗೆ ನೀವು ಈಗಾಗಲೇ ದೂರು ನೀಡಿದ್ದೀರಿ, ದೂರು ಸಂಖ್ಯೆ {num}, ಅದು ಇನ್ನೂ ಬಾಕಿ ಇದೆ. ಅದು ಈಗ ಸರಿಯಾಗಿದೆಯೇ? "
              "ಸರಿಯಾಗಿದ್ದರೆ 'ಹೌದು, ಸರಿಯಾಗಿದೆ' ಎನ್ನಿ. ಇದು ಬೇರೆ ಸಮಸ್ಯೆಯಾಗಿದ್ದರೆ 'ಹೊಸ ದೂರು' ಎನ್ನಿ.",
        "hi": "{desc} की शिकायत आप पहले ही कर चुके हैं, शिकायत नंबर {num}, और यह अभी खुली है। क्या यह ठीक हो गया है? "
              "हो गया हो तो 'हाँ, ठीक हो गया' कहिए। अगर यह कोई दूसरी समस्या है तो 'नई शिकायत' कहिए।",
    },
    "own_still_open": {
        "en": "You've already reported {desc}, complaint number {num}. It's still open and your voice is counted, "
              "so there's nothing more to do. If this is a different problem, say 'new complaint'.",
        "kn": "{desc} ಬಗ್ಗೆ ನೀವು ಈಗಾಗಲೇ ದೂರು ನೀಡಿದ್ದೀರಿ, ದೂರು ಸಂಖ್ಯೆ {num}. ಅದು ಇನ್ನೂ ಬಾಕಿ ಇದೆ, ನಿಮ್ಮ ಧ್ವನಿ ಈಗಾಗಲೇ ಸೇರಿದೆ. "
              "ಇದು ಬೇರೆ ಸಮಸ್ಯೆಯಾಗಿದ್ದರೆ 'ಹೊಸ ದೂರು' ಎನ್ನಿ.",
        "hi": "{desc} की शिकायत आप पहले ही कर चुके हैं, शिकायत नंबर {num}। यह अभी खुली है और आपकी आवाज़ गिनी जा चुकी है। "
              "अगर यह कोई दूसरी समस्या है तो 'नई शिकायत' कहिए।",
    },
    "own_kept": {
        "en": "Okay, I'll leave it as it is. It stays open and I'll keep tracking it.",
        "kn": "ಸರಿ, ಹಾಗೆಯೇ ಇರಿಸುತ್ತೇನೆ. ದೂರು ಬಾಕಿ ಇದೆ, ನಾನು ಗಮನಿಸುತ್ತಿರುತ್ತೇನೆ.",
        "hi": "ठीक है, इसे वैसे ही रहने देती हूँ। शिकायत खुली है और मैं इस पर नज़र रखूँगी।",
    },
    "already_reported": {
        "en": "You've already reported this one. It's complaint number {num}.",
        "kn": "ಇದನ್ನು ನೀವು ಈಗಾಗಲೇ ವರದಿ ಮಾಡಿದ್ದೀರಿ. ಇದು ದೂರು ಸಂಖ್ಯೆ {num}.",
        "hi": "यह आप पहले ही दर्ज कर चुके हैं। यह शिकायत नंबर {num} है।",
    },
    "list_none": {
        "en": "You haven't reported anything yet. Just tell me what's wrong around you.",
        "kn": "ನೀವು ಇನ್ನೂ ಯಾವುದೇ ದೂರು ನೀಡಿಲ್ಲ. ನಿಮ್ಮ ಸುತ್ತಮುತ್ತ ಏನು ಸಮಸ್ಯೆ ಇದೆ ಹೇಳಿ.",
        "hi": "आपने अभी तक कोई शिकायत दर्ज नहीं की है। बस बताइए आसपास क्या गड़बड़ है।",
    },
    "list_one": {
        "en": "You have one complaint: {item} {closing}",
        "kn": "ನೀವು ಒಂದು ದೂರು ನೀಡಿದ್ದೀರಿ: {item} {closing}",
        "hi": "आपकी एक शिकायत है: {item} {closing}",
    },
    "closing_open": {
        "en": "If it gets fixed, just tell me.",
        "kn": "ಇದು ಸರಿಯಾದರೆ ನನಗೆ ತಿಳಿಸಿ.",
        "hi": "ठीक हो जाए तो मुझे बताइए।",
    },
    "closing_resolved": {
        "en": "If the problem comes back, just tell me.",
        "kn": "ಸಮಸ್ಯೆ ಮತ್ತೆ ಬಂದರೆ ನನಗೆ ತಿಳಿಸಿ.",
        "hi": "समस्या फिर से आए तो मुझे बताइए।",
    },
    "list_many": {
        "en": "You have {n} complaints. {latest} {items} If any of these is fixed, just tell me.",
        "kn": "ನೀವು {n} ದೂರುಗಳನ್ನು ನೀಡಿದ್ದೀರಿ. {latest} {items} ಇವುಗಳಲ್ಲಿ ಯಾವುದಾದರೂ ಸರಿಯಾಗಿದ್ದರೆ ನನಗೆ ತಿಳಿಸಿ.",
        "hi": "आपकी {n} शिकायतें हैं। {latest} {items} इनमें से कोई ठीक हो गई हो तो मुझे बताइए।",
    },
    "filtered_none_resolved": {
        "en": "Not yet. None of your {n} complaints has been marked fixed so far. I'll keep tracking them.",
        "kn": "ಇನ್ನೂ ಇಲ್ಲ. ನಿಮ್ಮ {n} ದೂರುಗಳಲ್ಲಿ ಯಾವುದೂ ಇದುವರೆಗೆ ಪರಿಹಾರವಾಗಿಲ್ಲ. ನಾನು ಗಮನಿಸುತ್ತಿರುತ್ತೇನೆ.",
        "hi": "अभी नहीं। आपकी {n} शिकायतों में से कोई भी अब तक हल नहीं हुई है। मैं नज़र रखूँगी।",
    },
    "filtered_none_open": {
        "en": "Good news: all of your complaints have been marked fixed. Nothing is pending.",
        "kn": "ಒಳ್ಳೆಯ ಸುದ್ದಿ: ನಿಮ್ಮ ಎಲ್ಲಾ ದೂರುಗಳು ಪರಿಹಾರವಾಗಿವೆ. ಯಾವುದೂ ಬಾಕಿ ಇಲ್ಲ.",
        "hi": "अच्छी खबर: आपकी सभी शिकायतें हल हो चुकी हैं। कुछ भी बाकी नहीं है।",
    },
    "filtered_resolved_one": {
        "en": "Yes, one of them has been fixed: {items} {closing}",
        "kn": "ಹೌದು, ಒಂದು ದೂರು ಪರಿಹಾರವಾಗಿದೆ: {items} {closing}",
        "hi": "हाँ, एक शिकायत हल हो चुकी है: {items} {closing}",
    },
    "filtered_resolved_many": {
        "en": "Yes, {k} of your {n} complaints have been fixed. {items} {closing}",
        "kn": "ಹೌದು, ನಿಮ್ಮ {n} ದೂರುಗಳಲ್ಲಿ {k} ಪರಿಹಾರವಾಗಿವೆ. {items} {closing}",
        "hi": "हाँ, आपकी {n} शिकायतों में से {k} हल हो चुकी हैं। {items} {closing}",
    },
    "filtered_open_one": {
        "en": "Just one is still pending: {items} {closing}",
        "kn": "ಒಂದು ದೂರು ಮಾತ್ರ ಇನ್ನೂ ಬಾಕಿ ಇದೆ: {items} {closing}",
        "hi": "बस एक शिकायत अभी बाकी है: {items} {closing}",
    },
    "filtered_open_many": {
        "en": "{k} of your {n} complaints are still pending. {items} {closing}",
        "kn": "ನಿಮ್ಮ {n} ದೂರುಗಳಲ್ಲಿ {k} ಇನ್ನೂ ಬಾಕಿ ಇವೆ. {items} {closing}",
        "hi": "आपकी {n} शिकायतों में से {k} अभी बाकी हैं। {items} {closing}",
    },
    "filtered_item": {
        "en": "{ord}, {desc}; {who}.",
        "kn": "{ord}, {desc}; {who}.",
        "hi": "{ord}, {desc}; {who}।",
    },
    "filtered_item_single": {
        "en": "{desc}; {who}.",
        "kn": "{desc}; {who}.",
        "hi": "{desc}; {who}।",
    },
    "list_latest": {
        "en": "Here are the latest five.",
        "kn": "ಇತ್ತೀಚಿನ ಐದು ಹೀಗಿವೆ.",
        "hi": "ये रहीं सबसे नई पाँच।",
    },
    "item_lead": {  # "{ordinal}, {desc}. {status}, {people_phrase}."
        "en": "{ord}, {desc}: {status}, {who}.",
        "kn": "{ord}, {desc}: {status}, {who}.",
        "hi": "{ord}, {desc}: {status}, {who}।",
    },
    "item_single": {
        "en": "{desc}. It's {status}, and {who}.",
        "kn": "{desc}. ಇದು {status}, {who}.",
        "hi": "{desc}। यह {status} है, और {who}।",
    },
    "choose": {
        "en": "A few of your complaints match. {items} Which one do you mean?",
        "kn": "ನಿಮ್ಮ ಕೆಲವು ದೂರುಗಳು ಹೊಂದುತ್ತವೆ. {items} ಯಾವುದು ಎಂದು ಹೇಳಿ.",
        "hi": "आपकी कुछ शिकायतें मिलती हैं। {items} आप किसकी बात कर रहे हैं?",
    },
    "choose_item": {"en": "{ord}, {desc}.", "kn": "{ord}, {desc}.", "hi": "{ord}, {desc}।"},
    "confirm_vote_resolved": {
        "en": "Just to confirm: shall I mark {desc} as fixed?",
        "kn": "ಖಚಿತಪಡಿಸಿ: {desc} ಸರಿಯಾಗಿದೆ ಎಂದು ಗುರುತಿಸಲೇ?",
        "hi": "पक्का कर लूँ, क्या यह शिकायत हल हो चुकी है: {desc}?",
    },
    "confirm_vote_unresolved": {
        "en": "Just to confirm: shall I mark {desc} as still not fixed?",
        "kn": "ಖಚಿತಪಡಿಸಿ: {desc} ಇನ್ನೂ ಸರಿಯಾಗಿಲ್ಲ ಎಂದು ಗುರುತಿಸಲೇ?",
        "hi": "पक्का कर लूँ, क्या यह शिकायत अभी भी हल नहीं हुई है: {desc}?",
    },
    "voted_resolved_now": {
        "en": "Thanks, noted! Most reporters agree, so it's now marked as fixed.",
        "kn": "ಧನ್ಯವಾದಗಳು, ದಾಖಲಿಸಿದ್ದೇನೆ! ಹೆಚ್ಚಿನವರು ಒಪ್ಪಿರುವುದರಿಂದ ಇದು ಈಗ ಪರಿಹಾರವಾಗಿದೆ ಎಂದು ಗುರುತಿಸಲಾಗಿದೆ.",
        "hi": "धन्यवाद, दर्ज कर लिया! ज़्यादातर लोग सहमत हैं, इसलिए अब इसे हल माना गया है।",
    },
    "voted_resolved_solo": {
        "en": "Thanks, noted! It's now marked as fixed.",
        "kn": "ಧನ್ಯವಾದಗಳು, ದಾಖಲಿಸಿದ್ದೇನೆ! ಇದು ಈಗ ಪರಿಹಾರವಾಗಿದೆ ಎಂದು ಗುರುತಿಸಲಾಗಿದೆ.",
        "hi": "धन्यवाद, दर्ज कर लिया! अब इसे हल माना गया है।",
    },
    "voted_still_open": {
        "en": "Thanks, noted. It stays open for now: {r_of_n} say it's fixed.",
        "kn": "ಧನ್ಯವಾದಗಳು, ದಾಖಲಿಸಿದ್ದೇನೆ. ಸದ್ಯಕ್ಕೆ ಇದು ತೆರೆದೇ ಇರುತ್ತದೆ: {r_of_n} ಸರಿಯಾಗಿದೆ ಎಂದಿದ್ದಾರೆ.",
        "hi": "धन्यवाद, दर्ज कर लिया। फ़िलहाल यह खुली रहेगी: {r_of_n} ने कहा है कि यह ठीक हो गई।",
    },
    "voted_reopened": {
        "en": "Thanks for letting me know. I've marked it as not fixed, so it's open again.",
        "kn": "ತಿಳಿಸಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು. ಇನ್ನೂ ಸರಿಯಾಗಿಲ್ಲ ಎಂದು ಗುರುತಿಸಿದ್ದೇನೆ, ಹಾಗಾಗಿ ಇದು ಮತ್ತೆ ತೆರೆದಿದೆ.",
        "hi": "बताने के लिए धन्यवाद। मैंने इसे ठीक नहीं हुई चिह्नित किया है, इसलिए यह फिर से खुल गई है।",
    },
    "voted_unresolved": {
        "en": "Thanks, noted. It's still open, and your vote keeps it that way.",
        "kn": "ಧನ್ಯವಾದಗಳು, ದಾಖಲಿಸಿದ್ದೇನೆ. ಇದು ಇನ್ನೂ ತೆರೆದಿದೆ.",
        "hi": "धन्यवाद, दर्ज कर लिया। यह अभी भी खुली है।",
    },
    "cancelled": {"en": "No problem, I've dropped it.", "kn": "ಸರಿ, ಬಿಟ್ಟುಬಿಡೋಣ.", "hi": "कोई बात नहीं, रहने देते हैं।"},
    "help": {
        "en": "Tell me about any problem around you, like a pothole near the bus stop. You can also ask me "
              "to read out your complaints, or tell me when one gets fixed.",
        "kn": "ನಿಮ್ಮ ಸುತ್ತಮುತ್ತಲಿನ ಯಾವುದೇ ಸಮಸ್ಯೆ ಬಗ್ಗೆ ಹೇಳಿ, ಉದಾಹರಣೆಗೆ ಬಸ್ ನಿಲ್ದಾಣದ ಹತ್ತಿರ ಗುಂಡಿ. "
              "ನಿಮ್ಮ ದೂರುಗಳನ್ನು ಓದಿ ಹೇಳಲು ಕೇಳಬಹುದು, ಅಥವಾ ಯಾವುದಾದರೂ ಸರಿಯಾದಾಗ ತಿಳಿಸಬಹುದು.",
        "hi": "अपने आसपास की कोई भी समस्या बताइए, जैसे बस स्टॉप के पास गड्ढा। आप अपनी शिकायतें सुन सकते हैं, "
              "या कोई ठीक हो जाए तो मुझे बता सकते हैं।",
    },
    "login_required": {
        "en": "Please log in first, so I can file this under your nickname.",
        "kn": "ದಯವಿಟ್ಟು ಮೊದಲು ಲಾಗಿನ್ ಆಗಿ, ಆಗ ನಿಮ್ಮ ಅಡ್ಡಹೆಸರಿನಲ್ಲಿ ದಾಖಲಿಸುತ್ತೇನೆ.",
        "hi": "कृपया पहले लॉग इन करें, ताकि मैं इसे आपके उपनाम से दर्ज कर सकूँ।",
    },
    "service_error": {
        "en": "Sorry, something went wrong on my side: {detail}",
        "kn": "ಕ್ಷಮಿಸಿ, ನನ್ನ ಕಡೆಯಿಂದ ಏನೋ ತಪ್ಪಾಗಿದೆ: {detail}",
        "hi": "माफ़ कीजिए, मेरी तरफ़ से कुछ गड़बड़ हुई: {detail}",
    },
}

# Spoken status inside a sentence.
STATUS_SPOKEN = {
    "open": {"en": "still open", "kn": "ಇನ್ನೂ ಬಾಕಿ ಇದೆ", "hi": "अभी खुली"},
    "resolved": {"en": "marked as fixed", "kn": "ಪರಿಹಾರವಾಗಿದೆ", "hi": "हल हो चुकी"},
    "withdrawn": {"en": "withdrawn", "kn": "ಹಿಂಪಡೆಯಲಾಗಿದೆ", "hi": "वापस ली गई"},
}
ORDINALS = {
    "en": ["First", "Second", "Third", "Fourth", "Fifth"],
    "kn": ["ಮೊದಲನೆಯದು", "ಎರಡನೆಯದು", "ಮೂರನೆಯದು", "ನಾಲ್ಕನೆಯದು", "ಐದನೆಯದು"],
    "hi": ["पहली", "दूसरी", "तीसरी", "चौथी", "पाँचवीं"],
}
NUMBER_WORDS = {
    "en": ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"],
    "kn": ["ಸೊನ್ನೆ", "ಒಂದು", "ಎರಡು", "ಮೂರು", "ನಾಲ್ಕು", "ಐದು", "ಆರು", "ಏಳು", "ಎಂಟು", "ಒಂಬತ್ತು", "ಹತ್ತು"],
    "hi": ["शून्य", "एक", "दो", "तीन", "चार", "पाँच", "छह", "सात", "आठ", "नौ", "दस"],
}
CURRENT_LOCATION = {"en": "near you", "kn": "ನಿಮ್ಮ ಹತ್ತಿರ", "hi": "आपके पास"}


def has_templates(lang: str) -> bool:
    return lang in T["help"]


def pick(table: dict, lang: str):
    return table.get(lang) or table["en"]


def tidy(text: str) -> str:
    """Capitalise sentence starts (only affects Latin script) and collapse stray spaces."""
    text = re.sub(r"\s{2,}", " ", text).strip()
    return re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), text)


def say(key: str, lang: str, **kw) -> str:
    return tidy(pick(T[key], lang).format(**kw))


def number(n: int, lang: str) -> str:
    words = pick(NUMBER_WORDS, lang)
    return words[n] if 0 <= n < len(words) else str(n)


def ordinal(i: int, lang: str) -> str:
    words = pick(ORDINALS, lang)
    return words[i] if i < len(words) else str(i + 1)


def people(n: int, lang: str) -> str:
    """'4 people' as a sentence subject."""
    if lang == "kn":
        return f"{number(n, lang)} ಜನ"
    if lang == "hi":
        return f"{number(n, lang)} लोग"
    return "one person has" if n == 1 else f"{number(n, lang)} people have"


def who_reported(n: int, lang: str) -> str:
    if n <= 1:
        return pick({"en": "only you reported it", "kn": "ನೀವೊಬ್ಬರೇ ವರದಿ ಮಾಡಿದ್ದೀರಿ", "hi": "सिर्फ़ आपने दर्ज की है"}, lang)
    return pick({"en": f"{number(n, 'en')} people reported it",
                 "kn": f"{number(n, 'kn')} ಜನ ವರದಿ ಮಾಡಿದ್ದಾರೆ",
                 "hi": f"{number(n, 'hi')} लोगों ने दर्ज की है"}, lang)


def r_of_n(r: int, n: int, lang: str) -> str:
    return pick({"en": f"{number(r, 'en')} of {number(n, 'en')} reporters",
                 "kn": f"{number(n, 'kn')} ವರದಿಗಾರರಲ್ಲಿ {number(r, 'kn')} ಜನ",
                 "hi": f"{number(n, 'hi')} में से {number(r, 'hi')} लोगों"}, lang)


def describe(spoken: str, area: str | None, lang: str) -> str:
    """'the pothole in Kengeri' / 'ಕೆಂಗೇರಿ ಪ್ರದೇಶದಲ್ಲಿ ರಸ್ತೆ ಗುಂಡಿ' / 'केंगेरी में सड़क का गड्ढा'.
    Postpositions avoid having to inflect place names (Kannada is agglutinative)."""
    if lang == "kn":
        return f"{area} ಪ್ರದೇಶದಲ್ಲಿ {spoken}" if area else spoken
    if lang == "hi":
        return f"{area} में {spoken}" if area else spoken
    return f"the {spoken} in {area}" if area else f"the {spoken}"
