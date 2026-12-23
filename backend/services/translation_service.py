"""
SAMADHANX Translation & Multilingual Service
--------------------------------------------
Supports 8 Indian languages:
  English (en), Telugu (te), Hindi (hi), Tamil (ta),
  Kannada (kn), Malayalam (ml), Marathi (mr), Bengali (bn)

- Preserves the citizen's original text verbatim (never modifies it).
- Attempts configurable external translation API when TRANSLATION_API_URL / provider is configured.
- Gracefully falls back to an offline multilingual civic concept glossary translator so
  classification, meaning matching, and internal processing work accurately even offline.
- Provides localized notification templates in all 8 languages.
"""
import json
import logging
import re
import urllib.parse
import urllib.request
from typing import Dict, List, Optional, Tuple

from backend.config import settings

logger = logging.getLogger("samadhanx.translation")

SUPPORTED_LANGUAGES: Dict[str, str] = {
    "en": "English",
    "te": "Telugu",
    "hi": "Hindi",
    "ta": "Tamil",
    "kn": "Kannada",
    "ml": "Malayalam",
    "mr": "Marathi",
    "bn": "Bengali",
}

NATIVE_LANGUAGE_NAMES: Dict[str, str] = {
    "en": "English",
    "te": "తెలుగు",
    "hi": "हिन्दी",
    "ta": "தமிழ்",
    "kn": "ಕನ್ನಡ",
    "ml": "മലയാളം",
    "mr": "मराठी",
    "bn": "বাংলা",
}

# Distinguishing Devanagari markers for Marathi vs Hindi
MARATHI_MARKERS = [
    "आहे", "नाही", "आहेत", "माझ्या", "माझे", "आमच्या", "आम्ही", "करा", "येत",
    "पाणी", "रस्ता", "वीज", "कचरा", "तुटला", "तुटलेली", "झाला", "झाली", "दिवसांपासून",
    "कृपया", "तक्रार", "विभाग", "मध्ये", "येथे", "खड्डे", "असून", "गावातील",
    "ळ", "पडला", "गेले", "नाहीत", "शाळा", "पेन्शन",
]
HINDI_MARKERS = [
    "है", "हैं", "नहीं", "हमारे", "हमारी", "मेरा", "मेरी", "रहा", "रही", "रहे",
    "हो", "गया", "गई", "सड़क", "बिजली", "गड्ढा", "कृपया", "शिकायत", "दिनों",
    "से", "में", "पर", "के", "की", "का", "बहुत", "होती", "जा",
]

# Offline civic concept glossary across all 7 non-English Indic languages
# Used internally ONLY for translation_status='glossary_fallback' — original text is preserved!
CIVIC_GLOSSARY: List[Tuple[str, List[str]]] = [
    # Electricity
    ("electricity power cut", ["విద్యుత్", "కరెంట్", "కరెంటు", "बिजली", "करंट", "மின்சாரம்", "மின்வெட்டு", "ವಿದ್ಯುತ್", "ಕರೆಂಟ್", "വൈദ്യുതി", "കറന്റ്", "वीज", "विद्युत", "বিদ্যুৎ", "কারেন্ট"]),
    ("transformer", ["ట్రాన్స్‌ఫార్మర్", "ట్రాన్స్ఫార్మర్", "ट्रांसफार्मर", "டிரான்ஸ்பார்மர்", "ಟ್ರಾನ್ಸ್‌ಫಾರ್ಮರ್", "ട്രാൻസ്ഫോർമർ", "ट्रान्सफॉर्मर", "ট্রান্সফরমার"]),
    ("street light", ["వీధి దీపం", "వీధి దీపాలు", "వీధి లైట్లు", "स्ट्रीट लाइट", "बत्ती", "தெருவிளக்கு", "தெரு விளக்கு", "ಬೀದಿ ದೀಪ", "തെരുവ് വിളക്ക്", "पथदिवे", "रस्त्यावरील दिवे", "রাস্তার আলো", "স্ট্রিট লাইট"]),
    ("electric wire", ["వైర్", "విద్యుత్ తీగ", "तार", "மின் கம்பி", "ವೈರ್", "കമ്പി", "വയർ", "तार", "তার"]),
    ("voltage", ["వోల్టేజ్", "वोल्टेज", "மின்னழுத்தம்", "ವೋಲ್ಟೇಜ್", "വോൾട്ടേജ്", "व्होल्टेज", "ভোল্টেজ"]),
    ("power outage", ["విద్యుత్ సరఫరా లేదు", "కరెంట్ లేదు", "విద్యుత్ కోత", "बिजली नहीं", "बिजली कटौती", "மின்சாரம் இல்லை", "ಕರೆಂಟ್ ಇಲ್ಲ", "വൈദ്യുതി ഇല്ല", "वीज नाही", "বিদ্যুৎ নেই"]),

    # Water Supply
    ("drinking water", ["తాగునీరు", "తాగునీటి", "మంచి నీరు", "పీने का पानी", "पेयजल", "குடிநீர்", "ಕುಡಿಯುವ ನೀರು", "കുടിവെള്ളം", "पिण्याचे पाणी", "পানীয় জল"]),
    ("water supply", ["నీటి సరఫరా", "నీటి", "నీరు రావడం లేదు", "నీళ్లు రావడం లేదు", "నీరు", "पानी नहीं", "पानी की आपूर्ति", "पानी", "தண்ணீர்", "குழாய் நீர்", "ನೀರು", "ನೀರಿನ ಪೂರೈಕೆ", "വെള്ളം", "ജലവിതരണം", "पाणी", "पाणीपुरवठा", "জল", "পানি"]),
    ("water pipeline leak", ["పైపు పగిలి", "పైప్ లైన్", "పైప్", "నల్లా", "पाइप लाइन", "पाइप", "नल", "குழாய் உடைப்பு", "குழாய்", "ಪೈಪ್", "ನೀರಿನ ಪೈಪ್", "പൈപ്പ്", "പൈപ്പ് പൊട്ടി", "पाईप", "নল", "পাইপ"]),

    # Drainage / Sewage
    ("drainage sewage overflow", ["మురుగునీరు", "మురుగు", "డ్రైనేజ్", "డ్రైనేజి", "మ్యాన్ హోల్", "నాళా", "नाली", "सीवेज", "मैनहोल", "जलभराव", "गंदा पानी", "சாக்கடை", "கழிவுநீர்", "வடிகால்", "ಒಳಚರಂಡಿ", "ಚರಂಡಿ", "ഓട", "മലിനജലം", "ड्रेनेज", "गटार", "सांडपाणी", "নর্দমা", "ড্রেন", "পয়ঃনিষ্কাশন"]),

    # Sanitation / Garbage
    ("garbage waste sanitation", ["చెత్త", "చెత్తబుట్ట", "శుభ్రత", "పారిశుధ్యం", "కంపు", "कचरा", "कूड़ा", "गंदगी", "सफाई", "स्वच्छता", "குப்பை", "சுகாதாரம்", "தூய்மை", "ಕಸ", "ಸ್ವಚ್ಛತೆ", "മാലിന്യം", "ചവറ്", "ശുചിത്വം", "कचरा", "स्वच्छता", "ঘন আবর্জনা", "ময়লা", "আবর্জনা", "পরিষ্কার"]),

    # Roads & Public Works (exclude generic "repair" words that also appear in water/power complaints)
    ("road pothole", ["రోడ్డు", "గుంత", "గుంతలు", "రహదారి", "ఫుట్‌పాత్", "सड़क", "गड्ढा", "गड्ढे", "फुटपाथ", "சாலை", "குழி", "பள்ளம்", "ರಸ್ತೆ", "ಗುಂಡಿ", "ರಸ್ತೆ ದುರಸ್ತಿ", "റോഡ്", "കുഴി", "रस्ता", "खड्डे", "রাস্তা", "গর্ত"]),

    # Health
    ("hospital doctor medicine health", ["ఆసుపత్రి", "వైద్యం", "మందులు", "డాక్టర్", "దోమలు", "డెంగ్యూ", "ఫాగింగ్", "అనారోగ్యం", "अस्पताल", "दवा", "दवाइयां", "डॉक्टर", "मच्छर", "डेंगू", "फॉगिंग", "மருத்துவமனை", "மருந்து", "மருத்துவர்", "கொசு", "ಆಸ್ಪತ್ರೆ", "ಔಷಧಿ", "ವೈದ್ಯರು", "ಸೊಳ್ಳೆ", "ആശുപത്രി", "മരുന്ന്", "ഡോക്ടർ", "കൊതുക്", "रुग्णालय", "औषधे", "डॉक्टर", "डास", "হাসপাতাল", "ওষুধ", "ডাক্তার", "মশা"]),

    # Education
    ("school teacher education classroom", ["పాఠశాల", "స్కూల్", "ఉపాధ్యాయులు", "టీచర్", "తరగతి గది", "విద్య", "పుస్తకాలు", "స్కాలర్‌షిప్", "स्कूल", "विद्यालय", "शिक्षक", "कक्षा", "शिक्षा", "छात्रवृत्ति", "किताबें", "பள்ளி", "ஆசிரியர்", "வகுப்பறை", "கல்வி", "ಶಾಲೆ", "ಶಿಕ್ಷಕ", "ತರಗತಿ", "ಶಿಕ್ಷಣ", "സ്കൂൾ", "അധ്യാപകൻ", "ക്ലാസ്", "വിദ്യാഭ്യാസം", "शाळा", "शिक्षक", "वर्गखोली", "शिक्षण", "স্কুল", "বিদ্যালয়", "শিক্ষক", "শ্রেণিকক্ষ", "শিক্ষা"]),

    # Social Welfare
    ("pension ration welfare benefit", ["పెన్షన్", "పింఛన్", "రేషన్", "రేషన్ కార్డు", "సంక్షేమ", "సబ్సిడీ", "సర్టిఫికెట్", "ధృవీకరణ", "पेंशन", "राशन", "राशन कार्ड", "कल्याण", "सब्सिडी", "प्रमाणपत्र", "ओल्ड एज", "ஓய்வூதியம்", "ரேஷன்", "நலத்திட்டம்", "ಪಿಂಚಣಿ", "ರೇಷನ್", "ಕಲ್ಯಾಣ", "പെൻഷൻ", "റേഷൻ", "ക്ഷേമ", "पेन्शन", "रेशन", "कल्याण", "পেনশন", "রেশন", "কল্যাণ"]),

    # Police & Public Safety
    ("police public safety theft crime", ["పోలీసు", "పోలీస్", "భద్రత", "దొంగతనం", "నేరం", "గస్తీ", "వేధింపులు", "ట్రాఫిక్", "पुलिस", "सुरक्षा", "चोरी", "अपराध", "गश्त", "छेड़छाड़", "ट्रैफिक", "காவல்துறை", "போலீஸ்", "பாதுகாப்பு", "திருட்டு", "குற்றம்", "ಪೊಲೀಸ್", "ಸುರಕ್ಷತೆ", "ಕಳ್ಳತನ", "ಅಪರಾಧ", "പോലീസ്", "സുരക്ഷ", "മോഷണം", "കുറ്റകൃത്യം", "पोलीस", "सुरक्षा", "चोरी", "गुन्हा", "পুলিশ", "নিরাপত্তা", "চুরি", "অপরাধ"]),

    # Common temporal / severity terms
    ("urgent danger accident", ["ప్రమాదం", "అత్యవసరం", "షాక్", "మంటలు", "खतरा", "आपातकाल", "दुर्घटना", "आग", "ஆபத்து", "அவசரம்", "விபத்து", "ಅಪಾಯ", "ತುರ್ತು", "അപകടം", "അടിയന്തിരം", "धोका", "तातडीचे", "अपघात", "বিপদ", "জরুরি", "দুর্ঘটনা"]),
    ("not working broken damaged", ["పనిచేయడం లేదు", "పాడైంది", "విరిగిపోయింది", "లేదు", "बंद है", "खराब है", "टूटा", "नहीं", "வேலை செய்யவில்லை", "சேதம்", "ಇಲ್ಲ", "ಕೆಟ್ಟುಹೋಗಿದೆ", "തകർന്നു", "ഇല്ല", "नाही", "तुटला", "বন্ধ", "নষ্ট", "নেই"]),
    ("many days since week", ["రోజులుగా", "వారం", "నెల", "दिनों से", "सप्ताह", "महीने", "நாட்களாக", "வாரம்", "ದಿನಗಳಿಂದ", "ವಾರ", "ദിവസങ്ങളായി", "ആഴ്ച", "दिवसांपासून", "आठवडा", "দিন ধরে", "সপ্তাহ"]),
    ("public transport bus stop", ["బస్సు", "బస్సు స్టాప్", "రవాణా", "बस", "बस स्टॉप", "परिवहन", "பேருந்து", "ಬಸ್", "ಬಸ್ ನಿಲ್ದಾಣ", "ബസ്", "बस स्टॉप", "বাস", "বাস স্টপ"]),
]


def refine_devanagari_language(text: str) -> str:
    """Distinguish Marathi (mr) from Hindi (hi) when Devanagari script is detected."""
    if not text:
        return "hi"
    if "ळ" in text:
        return "mr"
    mr_score = sum(1 for w in MARATHI_MARKERS if w in text)
    hi_score = sum(1 for w in HINDI_MARKERS if w in text)
    if mr_score > hi_score and mr_score >= 1:
        return "mr"
    return "hi"


def _glossary_translate_to_english(text: str, source_lang: str) -> str:
    """Extract civic English concepts from Indic text for reliable offline internal routing."""
    matched_concepts: List[str] = []
    seen = set()
    for english_phrase, terms in CIVIC_GLOSSARY:
        for t in terms:
            if t in text:
                if english_phrase not in seen:
                    seen.add(english_phrase)
                    matched_concepts.append(english_phrase)
                break
    if matched_concepts:
        lang_label = SUPPORTED_LANGUAGES.get(source_lang, source_lang)
        return f"[{lang_label} civic issue] " + ", ".join(matched_concepts) + f". (Original: {text[:320]})"
    return text


def _call_libretranslate(text: str, source_lang: str, target_lang: str = "en") -> Optional[str]:
    url = settings.TRANSLATION_API_URL
    if not url:
        return None
    endpoint = url.rstrip("/")
    if not endpoint.endswith("/translate"):
        endpoint = endpoint + "/translate"
    payload = {
        "q": text,
        "source": source_lang if source_lang in SUPPORTED_LANGUAGES else "auto",
        "target": target_lang,
        "format": "text",
    }
    if settings.TRANSLATION_API_KEY:
        payload["api_key"] = settings.TRANSLATION_API_KEY
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=settings.TRANSLATION_TIMEOUT_SECONDS) as resp:
        body = json.loads(resp.read().decode("utf-8"))
        translated = body.get("translatedText")
        if translated and isinstance(translated, str):
            return translated.strip()
    return None


def _call_mymemory(text: str, source_lang: str, target_lang: str = "en") -> Optional[str]:
    if source_lang not in SUPPORTED_LANGUAGES or source_lang == target_lang:
        return None
    q = urllib.parse.quote(text[:480])
    pair = urllib.parse.quote(f"{source_lang}|{target_lang}")
    url = f"https://api.mymemory.translated.net/get?q={q}&langpair={pair}"
    if settings.TRANSLATION_API_KEY:
        url += f"&key={urllib.parse.quote(settings.TRANSLATION_API_KEY)}"
    req = urllib.request.Request(url, headers={"User-Agent": "SAMADHANX/2.0"})
    with urllib.request.urlopen(req, timeout=settings.TRANSLATION_TIMEOUT_SECONDS) as resp:
        body = json.loads(resp.read().decode("utf-8"))
        translated = (body.get("responseData") or {}).get("translatedText")
        if translated and isinstance(translated, str) and "MYMEMORY WARNING" not in translated.upper():
            return translated.strip()
    return None


# Romanized Telugu (Tanglish) markers and concept normalization dictionary
TANGLISH_MARKERS = {
    "ma", "maa", "mana", "maaku", "naku", "na", "naa", "memu", "veedhi", "veedhilo", "galli",
    "lo", "la", "daggara", "dagara", "pakka", "pakkana", "ravatledu", "ravatledhu",
    "rataledu", "radam", "raadam", "ravadam", "avvatledu", "avatledu", "avatledhu",
    "vastundi", "vasthundi", "ledhu", "ledu", "levu", "lev", "undi", "undhi", "unnayi", "unayi",
    "unnai", "chaala", "chala", "pedda", "chesi", "cheyandi", "cheyyandi", "dayachesi",
    "kavali", "avtundi", "avutundi", "poyindi", "poindi", "padindi", "padipoyindi",
    "velagatledu", "velagadam", "panicheyatledu", "panicheyadam", "sarigga", "sariga",
    "neellu", "neelu", "nillu", "neeru", "thagineeru", "thaguneeru", "neeti", "nalla",
    "gunthalu", "guntha", "chetha", "chettha", "kampu", "murugu", "manhole", "current",
    "karrentu", "karentu", "karent", "vidyut", "deepalu", "domalu", "dhoomalu",
    "aaspthri", "asupathri", "bandi", "roju", "rojulu", "rojuluga", "vaaram", "nelalu",
    "ippativaraku", "ventane", "problem", "samasya", "paadaindi", "padaindi", "pagilipoyindi",
    "pagilindi", "aagipoyindi", "agipoyindi", "ayyindi", "ayindi", "aindhi", "collony", "coloni",
}

TANGLISH_CONCEPT_MAP: List[Tuple[str, List[str]]] = [
    ("water supply", ["neellu", "neelu", "nillu", "neeru", "thagineeru", "thaguneeru", "neeti", "nalla", "manchi neeru", "drinking water", "water", "watar", "watter", "paani", "pani", "pipeline", "pipe", "borewell", "bore", "tap", "tanker", "jal"]),
    ("water not coming outage", ["water ravatledu", "neelu ravatledu", "neellu ravatledu", "neelu radam ledhu", "neelu radam ledu", "neellu radam ledhu", "neellu supply avvatledu", "neelu supply avvatledu", "water supply stopped", "water ledu", "neelu ledu", "neellu ledu", "neelu samasya", "neellu samasya", "no water", "water stopped", "water shortage", "low pressure", "pipe leak", "pipe leaking", "pipeline broken", "pagilipoyindi"]),
    ("electricity power cut", ["current", "karent", "karentu", "karrentu", "karrent", "curent", "electricity", "electricty", "electric", "power", "powar", "outage", "vidyut", "bijli", "transformer", "transfarmer", "wire", "pole", "shock", "spark", "sparking", "voltage", "fuse", "substation", "current sarigga ravatledu", "current ravatledu", "current ledu", "current problem"]),
    ("street light dark", ["street light", "streetlight", "streetlights", "street lights", "lamp", "light", "lights", "deepam", "deepalu", "velagatledu", "velagadam ledu", "panicheyatledu", "cheekati", "dark", "batti"]),
    ("drainage sewage overflow", ["drainage", "drain", "drinage", "drianage", "sewage", "sewer", "murugu", "muruguneeru", "manhole", "manhol", "gutter", "naali", "nali", "overflow", "overflowing", "blocked", "clogged", "waterlogging", "bad smell", "kampu", "stink", "dirty water"]),
    ("garbage waste sanitation", ["garbage", "garbege", "garbaje", "waste", "trash", "dustbin", "bin", "chetha", "chettha", "kachra", "kuda", "sanitation", "sweeping", "cleaning", "filthy", "dump", "litter", "municipal"]),
    ("road pothole repair", ["road", "rode", "rodd", "roddu", "road damage", "pothole", "potholes", "pot hole", "guntha", "gunthalu", "gaddha", "sadak", "footpath", "damaged road", "broken road", "tar", "asphalt", "highway", "crater"]),
    ("hospital medicine health", ["hospital", "hospitel", "clinic", "phc", "doctor", "medicine", "medicines", "levu", "health", "ambulance", "mosquito", "mosquitoes", "domalu", "dhoomalu", "dengue", "malaria", "fogging", "fever", "disease", "asupathri"]),
    ("school teacher education", ["school", "skool", "teacher", "teachers", "classroom", "education", "student", "students", "books", "scholarship", "college", "paathashala", "padai"]),
    ("pension ration welfare", ["pension", "penshan", "ration", "rashan", "welfare", "subsidy", "benefit", "scheme", "certificate", "old age", "widow"]),
    ("police public safety", ["police", "polic", "safety", "theft", "robbery", "crime", "harassment", "patrol", "traffic", "stolen", "unsafe", "fight"]),
]

CIVIC_STOPWORDS_TANGLISH = {
    "maa", "mana", "maaku", "naku", "naa", "memu", "lo", "la", "our", "in", "the",
    "is", "are", "was", "not", "no", "from", "since", "very", "please", "undi",
    "undhi", "ledu", "ledhu", "problem", "issue", "area", "street", "road", "colony",
    "village", "ward", "days", "day", "for", "and", "to", "of", "a", "an", "here",
    "near", "daggara", "dagara", "pakka", "pakkana", "veedhi", "veedhilo", "galli",
    "kavali", "cheyandi", "chesi", "dayachesi", "ventane", "chaala", "chala", "unnayi",
}


def _collapse_elongated(text: str) -> str:
    """Normalize stretched vowels/letters like 'ledhuuu' -> 'ledhu', 'chalaa' -> 'chala'."""
    return re.sub(r"([a-zA-Z])\1{2,}", r"\1", (text or "")).replace("aa", "a")


def detect_romanized_telugu(text: str) -> Tuple[bool, int]:
    """Detect Telugu written in English letters (Tanglish) or mixed English+Telugu."""
    collapsed = _collapse_elongated(text)
    tokens = re.findall(r"[a-zA-Z]+", (text or "").lower()) + re.findall(r"[a-zA-Z]+", collapsed.lower())
    if not tokens:
        return False, 0
    unique_tokens = set(tokens)
    hits = sum(1 for t in unique_tokens if t in TANGLISH_MARKERS)
    strong_markers = {
        "ravatledu", "ravatledhu", "avvatledu", "avatledu", "neellu", "neelu", "nillu",
        "chetha", "chettha", "murugu", "gunthalu", "velagatledu", "panicheyatledu",
        "karentu", "karrentu", "maa", "ma", "veedhi", "veedhilo", "undi", "undhi",
        "ledu", "ledhu", "radam", "raadam", "samasya", "sarigga", "ayyindi", "ayindi",
    }
    return hits >= 1 and (hits >= 2 or bool(unique_tokens & strong_markers)), hits


def normalize_mixed_text(text: str) -> str:
    """
    Normalize English, Telugu script, Hindi, Tanglish (Telugu in English letters),
    mixed-language text, and common spelling mistakes into canonical English concepts
    for accurate classification and cross-language clustering.
    Original citizen complaint text is NEVER altered.
    """
    clean = (text or "").strip()
    if not clean:
        return ""
    low = clean.lower()
    collapsed_low = _collapse_elongated(low)
    concepts: List[str] = []
    seen = set()

    # 1. Check Indic script glossary
    for english_phrase, terms in CIVIC_GLOSSARY:
        for t in terms:
            if t in clean or t.lower() in low:
                if english_phrase not in seen:
                    seen.add(english_phrase)
                    concepts.append(english_phrase)
                break

    # 2. Check Tanglish / English / misspelling concept map (on both raw & elongated-collapsed forms)
    tokens_str = " " + re.sub(r"[^a-z0-9\s]", " ", low) + " "
    collapsed_str = " " + re.sub(r"[^a-z0-9\s]", " ", collapsed_low) + " "
    for english_phrase, terms in TANGLISH_CONCEPT_MAP:
        for t in terms:
            if " " in t:
                matched = (t in low) or (t in collapsed_low)
            else:
                matched = (f" {t} " in tokens_str) or (f" {t} " in collapsed_str)
            if matched:
                if english_phrase not in seen:
                    seen.add(english_phrase)
                    concepts.append(english_phrase)
                break

    if concepts:
        return " ".join(concepts)
    return clean


def extract_canonical_topic(text: str) -> Optional[str]:
    """Return a clean short issue topic key for cross-language clustering (e.g. 'water_supply')."""
    norm = normalize_mixed_text(text).lower()
    priority_topics = [
        ("water_supply", ["water supply", "drinking water", "water pipeline", "water not coming"]),
        ("electricity", ["electricity power cut", "power outage", "transformer", "electric wire", "voltage"]),
        ("streetlights", ["street light"]),
        ("drainage", ["drainage sewage overflow"]),
        ("sanitation", ["garbage waste sanitation"]),
        ("roads", ["road pothole"]),
        ("health", ["hospital medicine health", "hospital doctor medicine health"]),
        ("education", ["school teacher education"]),
        ("social_welfare", ["pension ration welfare"]),
        ("police", ["police public safety"]),
    ]
    for key, phrases in priority_topics:
        if any(p in norm for p in phrases):
            return key
    return None


def translate_to_english(text: str, source_lang: str) -> Dict[str, str]:
    """
    Translate non-English complaint text to English for INTERNAL processing only.
    Returns dict: {translated_text, provider, status}
    Original complaint text is NEVER modified by callers.
    """
    clean = (text or "").strip()
    if not clean:
        return {"translated_text": "", "provider": "none", "status": "not_needed"}

    if source_lang in ("en", "unknown"):
        # Still normalize mixed English/Tanglish or misspelled civic phrasing internally
        norm = normalize_mixed_text(clean)
        is_tanglish, _ = detect_romanized_telugu(clean)
        if is_tanglish or (norm and norm != clean):
            return {
                "translated_text": norm if is_tanglish else f"{norm}. ({clean[:320]})",
                "provider": "multilingual_normalizer",
                "status": "normalized",
            }
        return {"translated_text": clean, "provider": "none", "status": "not_needed"}

    if source_lang == "mixed":
        norm = normalize_mixed_text(clean)
        return {
            "translated_text": f"{norm}. ({clean[:320]})" if norm != clean else clean,
            "provider": "multilingual_normalizer",
            "status": "normalized",
        }

    provider = settings.TRANSLATION_PROVIDER
    if provider == "none":
        fallback = _glossary_translate_to_english(clean, source_lang)
        return {
            "translated_text": fallback,
            "provider": "offline_civic_glossary",
            "status": "glossary_fallback" if fallback != clean else "unavailable",
        }

    # Try explicitly configured external API only when URL is set (or provider='mymemory')
    try:
        if provider == "libretranslate" or (provider == "auto" and settings.TRANSLATION_API_URL):
            res = _call_libretranslate(clean, source_lang, "en")
            if res:
                return {"translated_text": res, "provider": "libretranslate", "status": "translated"}
        elif provider == "mymemory":
            res = _call_mymemory(clean, source_lang, "en")
            if res:
                return {"translated_text": res, "provider": "mymemory", "status": "translated"}
    except Exception as exc:
        logger.warning("External translation failed (%s), using offline civic glossary fallback.", exc)

    # Reliable zero-latency offline civic glossary fallback
    fallback = _glossary_translate_to_english(clean, source_lang)
    return {
        "translated_text": fallback,
        "provider": "offline_civic_glossary",
        "status": "glossary_fallback" if fallback != clean else "unavailable",
    }


def get_translation_status() -> Dict[str, str]:
    return {
        "provider": settings.TRANSLATION_PROVIDER,
        "api_url_configured": "yes" if bool(settings.TRANSLATION_API_URL) else "no",
        "api_key_configured": "yes" if bool(settings.TRANSLATION_API_KEY) else "no",
        "supported_languages": list(SUPPORTED_LANGUAGES.keys()),
        "offline_fallback": "offline_civic_glossary",
    }


# Localized citizen notification messages (all 8 languages)
LOCALIZED_NOTIFICATIONS: Dict[str, Dict[str, Tuple[str, str]]] = {
    "complaint_submitted": {
        "en": ("Complaint Registered: {code}", "Your complaint has been registered and forwarded to {dept}. Status: {status}."),
        "te": ("ఫిర్యాదు నమోదైంది: {code}", "మీ ఫిర్యాదు నమోదై {dept} కు పంపబడింది. స్థితి: {status}."),
        "hi": ("शिकायत दर्ज की गई: {code}", "आपकी शिकायत दर्ज कर ली गई है और {dept} को भेज दी गई है। स्थिति: {status}।"),
        "ta": ("புகார் பதிவு செய்யப்பட்டது: {code}", "உங்கள் புகார் பதிவு செய்யப்பட்டு {dept} துறைக்கு அனுப்பப்பட்டுள்ளது. நிலை: {status}."),
        "kn": ("ದೂರು ದಾಖಲಾಗಿದೆ: {code}", "ನಿಮ್ಮ ದೂರು ದಾಖಲಾಗಿದ್ದು {dept} ಗೆ ಕಳುಹಿಸಲಾಗಿದೆ. ಸ್ಥಿತಿ: {status}."),
        "ml": ("പരാതി രജിസ്റ്റർ ചെയ്തു: {code}", "നിങ്ങളുടെ പരാതി രജിസ്റ്റർ ചെയ്ത് {dept} ലേക്ക് അയച്ചിട്ടുണ്ട്. നില: {status}."),
        "mr": ("तक्रार नोंदवली गेली: {code}", "तुमची तक्रार नोंदवली असून {dept} कडे पाठवली आहे. स्थिती: {status}."),
        "bn": ("অভিযোগ নথিভুক্ত হয়েছে: {code}", "আপনার অভিযোগ নথিভুক্ত করে {dept}-এ পাঠানো হয়েছে। অবস্থা: {status}।"),
    },
    "complaint_delayed": {
        "en": ("Delayed Complaint Alert: {code}", "Your complaint has exceeded its expected resolution date by {days} day(s) and has been prioritized for immediate attention."),
        "te": ("ఆలస్యమైన ఫిర్యాదు హెచ్చరిక: {code}", "మీ ఫిర్యాదు గడువు {days} రోజు(లు) మించిపోయింది. దీనికి అధిక ప్రాధాన్యత ఇవ్వబడింది."),
        "hi": ("विलंबित शिकायत सूचना: {code}", "आपकी शिकायत निर्धारित समय से {days} दिन अधिक लंबित है। इसे उच्च प्राथमिकता दी गई है।"),
        "ta": ("தாமதமான புகார் அறிவிப்பு: {code}", "உங்கள் புகார் {days} நாட்கள் தாமதமாகியுள்ளது. இதற்கு முன்னுரிமை அளிக்கப்பட்டுள்ளது."),
        "kn": ("ವಿಳಂಬವಾದ ದೂರಿನ ಸೂಚನೆ: {code}", "ನಿಮ್ಮ ದೂರು ನಿಗದಿತ ದಿನಾಂಕಕ್ಕಿಂತ {days} ದಿನ ವಿಳಂಬವಾಗಿದೆ. ತಕ್ಷಣದ ಆದ್ಯತೆ ನೀಡಲಾಗಿದೆ."),
        "ml": ("വൈകിയ പരാതി അറിയിപ്പ്: {code}", "നിങ്ങളുടെ പരാതി {days} ദിവസം വൈകിയിരിക്കുന്നു. ഇതിന് മുൻഗണന നൽകിയിട്ടുണ്ട്."),
        "mr": ("विलंबित तक्रार सूचना: {code}", "तुमची तक्रार निर्धारित वेळेपेक्षा {days} दिवस उशिरा आहे. तिला प्राधान्य दिले गेले आहे."),
        "bn": ("বিলম্বিত অভিযোগের সতর্কতা: {code}", "আপনার অভিযোগ নির্ধারিত সময়ের চেয়ে {days} দিন বিলম্বিত হয়েছে। এটি অগ্রাধিকার পেয়েছে।"),
    },
    "status_changed": {
        "en": ("Status Updated: {code}", "Your complaint status is now '{status}'. Update: {note}"),
        "te": ("స్థితి నవీకరించబడింది: {code}", "మీ ఫిర్యాదు స్థితి ఇప్పుడు '{status}'. వివరాలు: {note}"),
        "hi": ("स्थिति अपडेट हुई: {code}", "आपकी शिकायत की स्थिति अब '{status}' है। अपडेट: {note}"),
        "ta": ("நிலை புதுப்பிக்கப்பட்டது: {code}", "உங்கள் புகாரின் நிலை இப்போது '{status}'. விவரம்: {note}"),
        "kn": ("ಸ್ಥಿತಿ ನವೀಕರಿಸಲಾಗಿದೆ: {code}", "ನಿಮ್ಮ ದೂರಿನ ಸ್ಥಿತಿ ಈಗ '{status}'. ವಿವರ: {note}"),
        "ml": ("നില പുതുക്കി: {code}", "നിങ്ങളുടെ പരാതിയുടെ നില ഇപ്പോൾ '{status}' ആണ്. വിവരം: {note}"),
        "mr": ("स्थिती अद्यतनित झाली: {code}", "तुमच्या तक्रारीची स्थिती आता '{status}' आहे. माहिती: {note}"),
        "bn": ("অবস্থা আপডেট হয়েছে: {code}", "আপনার অভিযোগের অবস্থা এখন '{status}'। বিবরণ: {note}"),
    },
    "resolution_submitted": {
        "en": ("Please Confirm Resolution: {code}", "The department has marked your complaint as resolved. Please confirm if your issue is solved or reopen it."),
        "te": ("పరిష్కారాన్ని నిర్ధారించండి: {code}", "సంబంధిత శాఖ మీ ఫిర్యాదును పరిష్కరించినట్లు తెలిపింది. దయచేసి సమస్య పరిష్కారమైందో లేదో నిర్ధారించండి."),
        "hi": ("समाधान की पुष्टि करें: {code}", "विभाग ने आपकी शिकायत का समाधान दर्ज किया है। कृपया पुष्टि करें कि समस्या हल हो गई है या पुनः खोलें।"),
        "ta": ("தீர்வை உறுதிப்படுத்தவும்: {code}", "உங்கள் புகார் தீர்க்கப்பட்டதாக துறை தெரிவித்துள்ளது. சரியானதா என உறுதிப்படுத்தவும்."),
        "kn": ("ಪರಿಹಾರವನ್ನು ದೃಢೀಕರಿಸಿ: {code}", "ಇಲಾಖೆಯು ನಿಮ್ಮ ದೂರನ್ನು ಬಗೆಹರಿಸಿದೆ ಎಂದು ತಿಳಿಸಿದೆ. ದಯವಿಟ್ಟು ದೃಢೀಕರಿಸಿ."),
        "ml": ("പരിഹാരം സ്ഥിരീകരിക്കുക: {code}", "വകുപ്പ് നിങ്ങളുടെ പരാതി പരിഹരിച്ചതായി രേഖപ്പെടുത്തി. പ്രശ്നം പരിഹരിച്ചോ എന്ന് സ്ഥിരീകരിക്കുക."),
        "mr": ("निराकरणाची पुष्टी करा: {code}", "विभागाने तुमची तक्रार सोडवली असल्याचे कळवले आहे. कृपया पुष्टी करा किंवा पुन्हा उघडा."),
        "bn": ("সমাধান নিশ্চিত করুন: {code}", "বিভাগ আপনার অভিযোগটি সমাধান হয়েছে বলে জানিয়েছে। অনুগ্রহ করে নিশ্চিত করুন বা পুনরায় খুলুন।"),
    },
    "verified_resolved": {
        "en": ("Complaint Closed: {code}", "Thank you for confirming. Your complaint is now closed as Resolved."),
        "te": ("ఫిర్యాదు ముగిసింది: {code}", "నిర్ధారించినందుకు ధన్యవాదాలు. మీ ఫిర్యాదు పరిష్కరించబడినట్లు ముగిసింది."),
        "hi": ("शिकायत बंद: {code}", "पुष्टि के लिए धन्यवाद। आपकी शिकायत अब सफलतापूर्वक हल होकर बंद हो गई है।"),
        "ta": ("புகார் மூடப்பட்டது: {code}", "உறுதிப்படுத்தியதற்கு நன்றி. உங்கள் புகார் தீர்க்கப்பட்டு மூடப்பட்டது."),
        "kn": ("ದೂರು ಮುಕ್ತಾಯ: {code}", "ದೃಢೀಕರಿಸಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು. ನಿಮ್ಮ ದೂರು ಬಗೆಹರಿಸಲಾಗಿದೆ."),
        "ml": ("പരാതി അവസാനിപ്പിച്ചു: {code}", "സ്ഥിരീകരിച്ചതിന് നന്ദി. നിങ്ങളുടെ പരാതി പരിഹരിച്ച് അവസാനിപ്പിച്ചു."),
        "mr": ("तक्रार बंद: {code}", "पुष्टी केल्याबद्दल धन्यवाद. तुमची तक्रार यशस्वीरीत्या सोडवली गेली आहे."),
        "bn": ("অভিযোগ বন্ধ হয়েছে: {code}", "নিশ্চিত করার জন্য ধন্যবাদ। আপনার অভিযোগটি সমাধান হিসেবে বন্ধ হয়েছে।"),
    },
}


def format_localized_notification(notif_type: str, lang: str, **kwargs) -> Optional[Tuple[str, str]]:
    templates = LOCALIZED_NOTIFICATIONS.get(notif_type)
    if not templates:
        return None
    tpl = templates.get(lang) or templates.get("en")
    if not tpl:
        return None
    try:
        return tpl[0].format(**kwargs), tpl[1].format(**kwargs)
    except Exception:
        return None
