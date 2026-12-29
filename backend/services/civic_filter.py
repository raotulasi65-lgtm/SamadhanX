"""
Civic Grievance Relevance & Spam Filter for SAMADHANX.

Rejects clearly useless, spam, gibberish, greeting-only, or non-public complaints
BEFORE saving them to the database, while carefully preserving genuine public/civic
complaints written in English, Telugu, Hindi, Tamil, Kannada, Malayalam, Marathi,
Bengali, or Romanized mixed language (Tanglish/Hinglish/Telugish).
"""
import re
import unicodedata
from typing import Optional, Tuple

# Pure greetings / test / filler inputs
_TRIVIAL_EXACT = {
    "hi", "hii", "hiii", "hello", "hey", "heyy", "good morning", "good afternoon",
    "good evening", "good night", "gm", "gn", "test", "testing", "test complaint",
    "testing complaint", "test 123", "demo", "sample", "ok", "okay", "fine", "thanks",
    "thank you", "thankyou", "bye", "nice", "good", "bad", "nothing", "none", "na",
    "n/a", "asdf", "asdfgh", "qwerty", "abc", "abcd", "xyz", "hello world", "how are you",
    "what is your name", "who are you", "nice app", "cool", "lol", "haha", "hehe",
    "namaste", "vanakkam", "namaskaram", "salaam",
}

# Spam / clearly off-topic commercial or entertainment phrases
_SPAM_PATTERNS = [
    re.compile(r"\b(buy now|click here|free money|lottery|jackpot|casino|betting|crypto|bitcoin|forex|discount offer|promo code|earn from home|work from home job|loan approved|cheap iphone|whatsapp me|telegram group|subscribe my channel|follow me on instagram)\b", re.IGNORECASE),
    re.compile(r"(https?://\S+|www\.\S+)", re.IGNORECASE),
]

# Non-civic casual topics (rejected only when NO civic keyword is present)
_NON_CIVIC_TOPIC_RE = re.compile(
    r"\b(cricket|ipl|football|movie|cinema|actor|actress|hero|song|music|lyrics|recipe|biryani|pizza|burger|"
    r"birthday|anniversary|girlfriend|boyfriend|love you|marry me|joke|riddle|poem|story|homework|exam answer|"
    r"stock market|share price|weather today|horoscope|astrology|video game|pubg|free fire|instagram reel)\b",
    re.IGNORECASE,
)

# Broad multilingual civic/public-service terms across all 8 languages + romanized phrases
_CIVIC_TERMS = [
    # English civic core
    "water", "tap", "pipe", "pipeline", "borewell", "tank", "drinking", "supply", "leak", "leakage",
    "road", "pothole", "footpath", "asphalt", "highway", "street", "bridge", "speed breaker", "traffic", "signal", "zebra",
    "electric", "electricity", "power", "current", "outage", "cut", "transformer", "voltage", "wire", "cable", "pole", "shock", "spark", "meter", "bill", "fuse",
    "light", "lights", "streetlight", "street light", "lamp", "dark", "bulb",
    "garbage", "waste", "trash", "dustbin", "bin", "rubbish", "litter", "sweeping", "cleaning", "sanitation", "hygiene", "dead animal", "burning", "plastic", "smell", "foul", "stink", "toilet", "washroom", "restroom",
    "drain", "drainage", "sewer", "sewage", "gutter", "manhole", "culvert", "waterlog", "waterlogging", "flood", "stagnant", "overflow", "blocked", "clogged", "mud", "silt",
    "hospital", "clinic", "phc", "doctor", "nurse", "medicine", "medicines", "pharmacy", "ambulance", "vaccine", "mosquito", "mosquitoes", "dengue", "malaria", "fogging", "larva", "larvae", "health", "fever", "disease", "food safety", "dog", "stray", "bite",
    "school", "teacher", "classroom", "education", "student", "mid-day", "midday", "scholarship", "textbook", "college", "anganwadi",
    "pension", "ration", "welfare", "subsidy", "certificate", "aadhaar", "aadhar", "card", "government", "govt", "office", "bribe", "corruption", "municipal", "panchayat", "ward", "colony", "village", "mandal",
    "police", "safety", "unsafe", "theft", "stolen", "crime", "harassment", "eve teasing", "patrol", "robbery", "fight", "accident", "danger", "hazard", "emergency", "fire", "encroachment", "noise", "pollution", "smoke",
    "bus", "transport", "stop", "shelter", "auto", "metro", "railway", "park", "playground", "library", "wall", "building", "roof", "crack", "collapse", "damaged", "broken", "repair", "not working", "missing", "shortage", "delay", "problem", "issue", "complaint", "dirty", "tree", "branch",
    # Romanized Telugu / Hindi / Tamil / Kannada
    "neellu", "neelu", "nillu", "neeru", "thagineeru", "paani", "pani", "bijli", "karent", "karentu", "karrentu", "curent",
    "chetha", "chettha", "kachra", "kuda", "gandagi", "safai", "kuppa", "roddu", "guntha", "gunthalu", "sadak", "gaddha",
    "murugu", "naali", "nali", "deepalu", "batti", "ravatledu", "radam ledu", "panicheyatledu", "baledu", "ledu", "nahi aa", "nahin aa", "band hai", "kharab", "toota", "jam", "machhar", "domalu", "aspatal", "aaspthri", "schoolu", "rashan", "panchayati",
    # Telugu script
    "నీరు", "తాగునీరు", "నీళ్లు", "నల్లా", "పైపు", "రోడ్డు", "గుంత", "రహదారి", "కరెంట్", "విద్యుత్", "ట్రాన్స్", "వైర్", "స్తంభం",
    "వీధి", "దీపం", "దీపాలు", "లైట్", "చీకటి", "చెత్త", "శుభ్రత", "పారిశుధ్యం", "మురుగు", "డ్రైనేజ్", "మ్యాన్", "వాసన", "మరుగుదొడ్డి",
    "ఆసుపత్రి", "వైద్యం", "మందులు", "డాక్టర్", "దోమలు", "ఫాగింగ్", "డెంగ్యూ", "పాఠశాల", "ఉపాధ్యాయ", "పెన్షన్", "పింఛన్", "రేషన్",
    "ధృవీకరణ", "పోలీసు", "భద్రత", "దొంగతనం", "ప్రమాదం", "సమస్య", "ఫిర్యాదు", "మరమ్మతు", "బస్సు", "పార్క్", "వంతెన", "కుక్కలు",
    # Hindi / Marathi (Devanagari)
    "पानी", "पेयजल", "नल", "पाइप", "सड़क", "गड्ढा", "रस्ता", "खड्डे", "बिजली", "वीज", "तार", "ट्रांसफार्मर", "खंभा", "अंधेरा",
    "बत्ती", "लाइट", "पथदिवे", "कचरा", "गंदगी", "सफाई", "कूड़ा", "नाली", "गटार", "सीवेज", "मैनहोल", "जलभराव", "बदबू", "शौचालय",
    "अस्पताल", "रुग्णालय", "दवा", "औषधे", "डॉक्टर", "मच्छर", "डेंगू", "स्कूल", "शाळा", "शिक्षक", "पेंशन", "पेन्शन", "राशन", "रेशन",
    "प्रमाणपत्र", "पुलिस", "पोलीस", "सुरक्षा", "चोरी", "दुर्घटना", "समस्या", "शिकायत", "तक्रार", "मरम्मत", "बस", "पार्क", "पुल",
    # Tamil
    "தண்ணீர்", "குடிநீர்", "குழாய்", "சாலை", "குழி", "மின்சாரம்", "மின்வெட்டு", "கம்பி", "விளக்கு", "குப்பை", "சுகாதாரம்",
    "சாக்கடை", "கழிவுநீர்", "மருத்துவமனை", "மருந்து", "கொசு", "பள்ளி", "ஆசிரியர்", "ஓய்வூதியம்", "ரேஷன்", "காவல்துறை", "பாதுகாப்பு",
    "பேருந்து", "புகார்", "பிரச்சினை", "சேதம்",
    # Kannada
    "ನೀರು", "ಕುಡಿಯುವ", "ಪೈಪ್", "ರಸ್ತೆ", "ಗುಂಡಿ", "ವಿದ್ಯುತ್", "ಕರೆಂಟ್", "ಕಂಬ", "ದೀಪ", "ಕಸ", "ಸ್ವಚ್ಛತೆ", "ಚರಂಡಿ",
    "ಆಸ್ಪತ್ರೆ", "ಔಷಧಿ", "ಸೊಳ್ಳೆ", "ಶಾಲೆ", "ಶಿಕ್ಷಕ", "ಪಿಂಚಣಿ", "ರೇಷನ್", "ಪೊಲೀಸ್", "ಸುರಕ್ಷತೆ", "ಬಸ್", "ದೂರು", "ಸಮಸ್ಯೆ",
    # Malayalam
    "വെള്ളം", "കുടിവെള്ളം", "പൈപ്പ്", "റോഡ്", "കുഴി", "വൈദ്യുതി", "കറന്റ്", "വിളക്ക്", "മാലിന്യം", "ചവറ്", "ഓട",
    "ആശുപത്രി", "മരുന്ന്", "കൊതുക്", "സ്കൂൾ", "അധ്യാപക", "പെൻഷൻ", "റേഷൻ", "പോലീസ്", "സുരക്ഷ", "ബസ്", "പരാതി", "പ്രശ്നം",
    # Bengali
    "জল", "পানীয়", "পাইপ", "রাস্তা", "গর্ত", "বিদ্যুৎ", "তার", "আলো", "আবর্জনা", "ময়লা", "নর্দমা", "ড্রেন",
    "হাসপাতাল", "ওষুধ", "মশা", "স্কুল", "শিক্ষক", "পেনশন", "রেশন", "পুলিশ", "নিরাপত্তা", "বাস", "অভিযোগ", "সমস্যা",
]

_ASCII_CONSONANT_RUN_RE = re.compile(r"[bcdfghjklmnpqrstvwxz]{6,}", re.IGNORECASE)
_TRIPLE_REPEAT_RE = re.compile(r"(.)\1{4,}")


def _is_gibberish_text(text: str) -> bool:
    letters = [c for c in text if unicodedata.category(c).startswith("L")]
    if len(letters) < 5:
        return True
    # Almost all identical characters
    if len(set(c.lower() for c in letters)) <= 2:
        return True
    if _TRIPLE_REPEAT_RE.search(text):
        return True
    # For pure ASCII text, check vowel ratio / keyboard mash
    if text.isascii():
        words = [w for w in re.findall(r"[a-zA-Z]+", text) if len(w) >= 3]
        if not words:
            return True
        bad_words = 0
        for w in words:
            low = w.lower()
            if _ASCII_CONSONANT_RUN_RE.search(low) or (len(low) >= 5 and not re.search(r"[aeiouy]", low)):
                bad_words += 1
        if bad_words >= max(1, len(words) // 2 + (len(words) % 2)):
            return True
    return False


def assess_civic_relevance(title: Optional[str], description: str) -> Tuple[bool, str]:
    """
    Validate whether a submission is a genuine public/civic complaint.
    Returns (is_valid, user_friendly_error_message).
    """
    combined = f"{title or ''} {description or ''}".strip()
    desc = (description or "").strip()

    if len(desc) < 10:
        return False, "Please describe a genuine public or civic problem in at least 10 characters."

    low_desc = re.sub(r"[!.?,;:\s]+", " ", desc.lower()).strip()
    low_combined = re.sub(r"\s+", " ", combined.lower()).strip()

    if low_desc in _TRIVIAL_EXACT or low_combined in _TRIVIAL_EXACT:
        return False, "This message does not look like a public complaint. Please describe an actual civic issue (for example, water supply, road damage, electricity, sanitation, drainage, health, or street lighting)."

    if re.fullmatch(r"[\d\s\W_]+", desc):
        return False, "Please enter a valid description of a public issue using words, not only numbers or symbols."

    if _is_gibberish_text(desc):
        return False, "Your complaint text appears invalid or unclear. Please clearly describe a real public issue so it can be sent to the right department."

    for pat in _SPAM_PATTERNS:
        if pat.search(combined):
            return False, "Promotional content, links, or spam messages are not accepted as public complaints."

    has_civic_keyword = any(term in low_combined for term in _CIVIC_TERMS)

    if _NON_CIVIC_TOPIC_RE.search(low_combined) and not has_civic_keyword:
        return False, "This portal accepts only public and civic complaints (water, roads, electricity, sanitation, drainage, health, schools, welfare, transport, or public safety)."

    if not has_civic_keyword:
        # Very short/vague non-civic messages without any public-service indicator
        words = [w for w in re.findall(r"[\w]+", desc) if len(w) >= 2]
        if len(words) < 5:
            return False, "Please provide more details about the public or civic issue (such as water supply, roads, power, garbage, drainage, streetlights, health, or public safety)."

    return True, ""
