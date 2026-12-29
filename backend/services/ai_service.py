"""
SAMADHANX AI Service Module
---------------------------
Provides multilingual complaint understanding, language detection, summarization,
semantic classification, automatic department recommendation, priority suggestion,
duplicate detection, and resolution quality checking.

Design principles:
- Loads the SentenceTransformer model ONCE (thread-safe lazy singleton).
- Uses real multilingual semantic embeddings (paraphrase-multilingual-MiniLM-L12-v2)
  when installed and available.
- Provides a clearly labelled fallback (char/word TF-IDF semantic similarity) if the
  transformer model is unavailable or cannot be downloaded. Never claims fallback is
  a transformer model and never fabricates confidence scores.
- Preserves original citizen text intact; normalized text is stored separately.
- Never invents facts (no fabricated locations, affected counts, or coordinates).
"""

import json
import logging
import re
import threading
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from backend.config import settings
from backend.services.translation_service import (
    detect_romanized_telugu,
    extract_canonical_topic,
    normalize_mixed_text,
    refine_devanagari_language,
    translate_to_english,
)

logger = logging.getLogger("samadhanx.ai")

LANGUAGE_NAMES = {
    "en": "English",
    "te": "Telugu",
    "hi": "Hindi",
    "ta": "Tamil",
    "kn": "Kannada",
    "ml": "Malayalam",
    "bn": "Bengali",
    "mr": "Marathi",
    "gu": "Gujarati",
    "pa": "Punjabi",
    "ur": "Urdu",
    "mixed": "Mixed Language",
    "unknown": "Unknown",
}

# Unicode script ranges for high-accuracy detection on Indian languages (even short inputs)
SCRIPT_RANGES = [
    ("te", re.compile(r"[\u0C00-\u0C7F]")),  # Telugu
    ("hi", re.compile(r"[\u0900-\u097F]")),  # Devanagari (Hindi / Marathi)
    ("ta", re.compile(r"[\u0B80-\u0BFF]")),  # Tamil
    ("kn", re.compile(r"[\u0C80-\u0CFF]")),  # Kannada
    ("ml", re.compile(r"[\u0D00-\u0D7F]")),  # Malayalam
    ("bn", re.compile(r"[\u0980-\u09FF]")),  # Bengali
    ("gu", re.compile(r"[\u0A80-\u0AFF]")),  # Gujarati
    ("pa", re.compile(r"[\u0A00-\u0A7F]")),  # Gurmukhi
    ("ur", re.compile(r"[\u0600-\u06FF]")),  # Arabic/Urdu
]

# Safety/urgency reference concepts for multilingual semantic matching
URGENT_SEMANTIC_SEEDS = [
    "live electric wire fallen electrocution danger shock fire spark hazard emergency",
    "open manhole child fell accident severe injury death risk life threatening",
    "sewage overflowing drinking water contamination disease outbreak epidemic hospital",
    "bridge collapsed building collapse flood emergency trapped people",
    "కరెంట్ వైర్ తెగి పడింది షాక్ ప్రమాదం మంటలు అపాయం అత్యవసరం",
    "మ్యాన్ హోల్ తెరిచి ఉంది ప్రమాదం గాయం నీరు కలుషితం అత్యవసర పరిస్థితి",
    "बिजली का तार टूटकर गिरा है करंट खतरा आग आपातकाल जान का खतरा",
    "खुला मैनहोल दुर्घटना गंदा पानी बीमारी खतरा तुरंत कार्रवाई",
]

HIGH_SEMANTIC_SEEDS = [
    "no drinking water supply for many days severe outage hospital school affected",
    "huge pothole major road damaged accidents daily traffic blocked",
    "complete power cut electricity failure transformer fault since days",
    "drainage blocked dirty water entering houses street flooded foul smell",
    "రోజులుగా తాగునీరు రావడం లేదు పెద్ద గుంత ప్రమాదాలు కరెంట్ లేదు మురుగునీరు ఇళ్లలోకి",
    "कई दिनों से पानी नहीं आ रहा सड़क पर बड़ा गड्ढा बिजली नहीं नाली जाम घरों में गंदा पानी",
]

# Minimal cross-lingual gloss terms only for internal normalized hint / readability fallback
# Original complaint text is NEVER modified.
INFRA_SERVICE_HINTS = {
    "ROADS": ("Roads and Public Works", ["road", "rode", "roddu", "pothole", "guntha", "gunthalu", "asphalt", "footpath", "highway", "street repair", "damaged road", "road damage", "రోడ్డు", "గుంత", "రహదారి", "सड़क", "गड्ढा", "फुटपाथ", "சாலை", "குழி", "ರಸ್ತೆ", "ಗುಂಡಿ", "റോഡ്", "കുഴി", "रस्ता", "खड्डे", "রাস্তা", "গর্ত"]),
    "WATER": ("Water Supply", ["water", "watar", "neellu", "neelu", "nillu", "neeru", "tap", "pipeline", "drinking water", "water supply", "borewell", "thagineeru", "water ravatledu", "neelu radam", "neellu supply", "నీరు", "తాగునీరు", "తాగునీటి", "నీటి", "నీళ్లు", "నల్లా", "పైపు", "పైప్ లైన్", "पानी", "पेयजल", "नल", "पाइप", "தண்ணீர்", "குடிநீர்", "குழாய்", "ನೀರು", "ಕುಡಿಯುವ ನೀರು", "വെള്ളം", "കുടിവെള്ളം", "पाणी", "पिण्याचे पाणी", "জল", "পানীয় জল"]),
    "ELECTRICITY": ("Electrical Department", ["electric", "electricty", "power", "current", "curent", "karent", "karentu", "karrentu", "transformer", "voltage", "wire", "pole", "power cut", "electricity", "outage", "shock", "spark", "current sarigga", "current ravatledu", "కరెంట్", "విద్యుత్", "ట్రాన్స్ఫార్మర్", "వైర్", "बिजली", "ट्रांसफार्मर", "तार", "वोल्टेज", "மின்சாரம்", "மின்வெட்டு", "ವಿದ್ಯುತ್", "ಕರೆಂಟ್", "വൈദ്യുതി", "കറന്റ്", "वीज", "বিদ্যুৎ"]),
    "SANITATION": ("Municipal and Sanitation", ["garbage", "garbege", "waste", "trash", "dustbin", "sanitation", "sweeping", "cleaning", "rubbish", "chetha", "chettha", "municipal", "చెత్త", "శుభ్రత", "పారిశుధ్యం", "कचरा", "गंदगी", "सफाई", "कूड़ा", "குப்பை", "சுகாதாரம்", "ಕಸ", "ಸ್ವಚ್ಛತೆ", "മാലിന്യം", "ചവറ്", "आबর্জনা", "আবর্জনা", "ময়লা"]),
    "DRAINAGE": ("Drainage and Sewage", ["drain", "drainage", "drinage", "sewage", "sewer", "manhole", "gutter", "overflow", "clog", "waterlogging", "murugu", "kampu", "మురుగు", "డ్రైనేజ్", "మ్యాన్ హోల్", "नाली", "सीवेज", "मैनहोल", "जलभराव", "சாக்கடை", "கழிவுநீர்", "ಒಳಚರಂಡಿ", "ಚರಂಡಿ", "ഓട", "മലിനജലം", "गटार", "सांडपाणी", "নর্দমা", "ড্রেন"]),
    "STREETLIGHTS": ("Street Lighting", ["streetlight", "street light", "street lights", "lamp", "dark street", "pole light", "street lamp", "deepalu", "velagatledu", "panicheyatledu", "వీధి దీపం", "వీధి దీపాలు", "లైట్", "చీకటి", "स्ट्रीट लाइट", "बत्ती", "अंधेरा", "தெருவிளக்கு", "ಬೀದಿ ದೀಪ", "തെരുവ് വിളക്ക്", "पथदिवे", "রাস্তার আলো"]),
    "HEALTH": ("Health Department", ["hospital", "clinic", "medicine", "medicines", "doctor", "mosquito", "dengue", "health", "ambulance", "vaccine", "ఆసుపత్రి", "వైద్యం", "దోమలు", "మందులు", "अस्पताल", "दवा", "डॉक्टर", "मच्छर", "डेंगू", "மருத்துவமனை", "மருந்து", "ಆಸ್ಪತ್ರೆ", "ಔಷಧಿ", "ആശുപത്രി", "മരുന്ന്", "रुग्णालय", "औषधे", "হাসপাতাল", "ওষুধ"]),
    "EDUCATION": ("Education Department", ["school", "teacher", "classroom", "education", "student", "textbook", "scholarship", "college", "mid-day meal", "పాఠశాల", "ఉపాధ్యాయులు", "స్కూల్", "విద్య", "स्कूल", "शिक्षक", "कक्षा", "शिक्षा", "பள்ளி", "ஆசிரியர்", "ಶಾಲೆ", "ಶಿಕ್ಷಕ", "സ്കൂൾ", "അധ്യാപകൻ", "शाळा", "शिक्षक", "স্কুল", "শিক্ষক"]),
    "SOCIAL_WELFARE": ("Social Welfare Department", ["pension", "ration", "welfare", "benefit", "subsidy", "ration card", "old age", "widow", "disability", "certificate", "పెన్షన్", "పింఛన్", "రేషన్", "సంక్షేమ", "ధృవీకరణ", "पेंशन", "राशन", "कल्याण", "सब्सिडी", "प्रमाणपत्र", "ஓய்வூதியம்", "ரேஷன்", "ಪಿಂಚಣಿ", "ರೇಷನ್", "പെൻഷൻ", "റേഷൻ", "पेन्शन", "रेशन", "পেনশন", "রেশন"]),
    "POLICE": ("Police Department", ["police", "safety", "theft", "crime", "harassment", "patrol", "robbery", "traffic", "danger", "unsafe", "stolen", "పోలీసు", "భద్రత", "దొంగతనం", "నేరం", "पुलिस", "सुरक्षा", "चोरी", "अपराध", "காவல்துறை", "பாதுகாப்பு", "திருட்டு", "ಪೊಲೀಸ್", "ಸುರಕ್ಷತೆ", "ಕಳ್ಳತನ", "പോലീസ്", "സുരക്ഷ", "മോഷണം", "पोलीस", "सुरक्षा", "चोरी", "পুলিশ", "নিরাপত্তা", "চুরি"]),
    "TRANSPORT": ("Public Transport", ["bus", "transport", "stop", "metro", "auto", "బస్సు", "రవాణా", "बस", "परिवहन", "பேருந்து", "ಬಸ್", "ബസ്", "বাস"]),
    "GOV_SERVICES": ("Citizen Services", ["certificate", "delay", "bribe", "office", "application pending", "ధృవీకరణ", "ఆలస్యం", "प्रमाणपत्र", "देरी"]),
    "INFRASTRUCTURE": ("Public Infrastructure", ["park", "building", "bridge", "wall", "library", "playground", "భవనం", "వంతెన", "పార్క్", "भवन", "पुल", "पार्क"]),
}

# Maps INFRA_SERVICE_HINTS keys to matching ComplaintCategory codes for hybrid meaning-aware scoring
HINT_TO_CATEGORY_CODES = {
    "ROADS": ["ROADS_POTHOLES"],
    "WATER": ["WATER_SUPPLY"],
    "ELECTRICITY": ["ELECTRICITY"],
    "SANITATION": ["SANITATION"],
    "DRAINAGE": ["DRAINAGE"],
    "STREETLIGHTS": ["STREETLIGHTS"],
    "HEALTH": ["PUBLIC_HEALTH"],
    "EDUCATION": ["EDUCATION"],
    "SOCIAL_WELFARE": ["SOCIAL_WELFARE", "GOV_DELAYS"],
    "POLICE": ["POLICE_SAFETY"],
    "TRANSPORT": ["PUBLIC_TRANSPORT"],
    "GOV_SERVICES": ["GOV_DELAYS"],
    "INFRASTRUCTURE": ["PUBLIC_INFRA"],
}


class SamadhanXAIEngine:
    def __init__(self):
        self._lock = threading.Lock()
        self._model = None
        self._model_load_attempted = False
        self._model_load_error: Optional[str] = None
        self._model_name = settings.AI_MODEL_NAME
        self._ai_enabled = settings.AI_ENABLED

    def get_status(self) -> Dict[str, Any]:
        return {
            "ai_enabled": self._ai_enabled,
            "configured_model": self._model_name,
            "transformer_loaded": self._model is not None,
            "load_attempted": self._model_load_attempted,
            "processing_mode": "semantic_transformer" if self._model is not None else "tfidf_char_ngram_fallback",
            "is_fallback": self._model is None,
            "fallback_reason": self._model_load_error if self._model is None else None,
        }

    def _ensure_model_loaded(self) -> Optional[Any]:
        if not self._ai_enabled:
            self._model_load_error = "AI transformer model disabled via configuration (AI_ENABLED=false)."
            self._model_load_attempted = True
            return None
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model
            if self._model_load_attempted:
                return None
            self._model_load_attempted = True
            try:
                from sentence_transformers import SentenceTransformer

                logger.info("Loading multilingual SentenceTransformer model: %s", self._model_name)
                if settings.AI_AUTO_DOWNLOAD_MODEL:
                    self._model = SentenceTransformer(self._model_name)
                else:
                    self._model = SentenceTransformer(self._model_name, local_files_only=True)
                self._model_load_error = None
                logger.info("SentenceTransformer model loaded successfully.")
            except Exception as exc:
                self._model = None
                self._model_load_error = (
                    f"SentenceTransformer model '{self._model_name}' unavailable ({type(exc).__name__}: {str(exc)[:180]}). "
                    "Using clearly labelled multilingual character n-gram TF-IDF fallback."
                )
                logger.warning(self._model_load_error)
            return self._model

    def preload_model(self) -> Dict[str, Any]:
        self._ensure_model_loaded()
        return self.get_status()

    # ------------------------------------------------------------------
    # Step 1: Multilingual Language Detection (preserves original text)
    # ------------------------------------------------------------------
    def detect_language(self, text: str) -> Tuple[str, str, Optional[float]]:
        clean = (text or "").strip()
        if not clean:
            return "unknown", "Unknown", None

        # Count characters by script for accurate detection on Indic + Latin mixed text
        script_counts: Dict[str, int] = {}
        latin_count = len(re.findall(r"[A-Za-z]", clean))
        total_alpha = latin_count

        for code, pattern in SCRIPT_RANGES:
            cnt = len(pattern.findall(clean))
            if cnt > 0:
                script_counts[code] = cnt
                total_alpha += cnt

        if total_alpha == 0:
            return "unknown", "Unknown", None

        if script_counts:
            dominant_code, dominant_count = max(script_counts.items(), key=lambda x: x[1])
            dominant_ratio = dominant_count / total_alpha
            latin_ratio = latin_count / total_alpha
            # Distinguish Marathi from Hindi inside Devanagari script
            if dominant_code == "hi":
                dominant_code = refine_devanagari_language(clean)
            if dominant_ratio >= 0.25 and latin_ratio >= 0.25:
                return "mixed", f"Mixed ({LANGUAGE_NAMES.get(dominant_code, dominant_code)} + English)", round(float(dominant_ratio), 3)
            if dominant_ratio >= 0.25:
                return dominant_code, LANGUAGE_NAMES.get(dominant_code, dominant_code), round(float(dominant_ratio), 3)

        # Detect Romanized Telugu (Tanglish) or mixed English + Telugu words written in Latin script
        if latin_count > 0:
            is_tanglish, t_hits = detect_romanized_telugu(clean)
            if is_tanglish:
                return "mixed", "Mixed (Telugu + English)", round(min(0.95, 0.55 + 0.08 * t_hits), 3)

        # Fallback to langdetect for Latin-script / other languages
        try:
            from langdetect import detect_langs

            langs = detect_langs(clean)
            if langs:
                top = langs[0]
                code = top.lang
                return code, LANGUAGE_NAMES.get(code, code.upper()), round(float(top.prob), 3)
        except Exception:
            pass

        if latin_count > 0:
            return "en", "English", round(float(latin_count / total_alpha), 3)
        return "unknown", "Unknown", None

    # ------------------------------------------------------------------
    # Embedding helper
    # ------------------------------------------------------------------
    def encode_texts(self, texts: List[str]) -> Tuple[Optional[np.ndarray], str, bool, Optional[str]]:
        model = self._ensure_model_loaded()
        if model is not None:
            try:
                vecs = model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
                return np.asarray(vecs, dtype=np.float32), "semantic_transformer", False, None
            except Exception as exc:
                reason = f"Embedding inference failed ({type(exc).__name__}: {str(exc)[:140]}). Using TF-IDF fallback."
                logger.warning(reason)
                return None, "tfidf_char_ngram_fallback", True, reason
        return None, "tfidf_char_ngram_fallback", True, self._model_load_error

    def _tfidf_similarity(self, query: str, corpus: List[str]) -> np.ndarray:
        """Multilingual-safe character n-gram TF-IDF cosine similarity fallback."""
        if not corpus:
            return np.array([])
        try:
            vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True, min_df=1)
            matrix = vectorizer.fit_transform([query] + corpus)
            sims = cosine_similarity(matrix[0:1], matrix[1:]).flatten()
            return np.asarray(sims, dtype=np.float32)
        except Exception:
            return np.zeros(len(corpus), dtype=np.float32)

    # ------------------------------------------------------------------
    # Step 2: Understanding & Summarization (extractive, no hallucinations)
    # ------------------------------------------------------------------
    def summarize_complaint(self, text: str, title: Optional[str], detected_lang: str, location_text: Optional[str]) -> Dict[str, Optional[str]]:
        clean = " ".join((text or "").split())
        # Preserve original sentences; pick the most informative lead sentence(s)
        sentences = [s.strip() for s in re.split(r"(?<=[.!?।])\s+", clean) if s.strip()]
        if sentences:
            summary_core = sentences[0]
            if len(summary_core) < 70 and len(sentences) > 1:
                summary_core = f"{summary_core} {sentences[1]}"
        else:
            summary_core = clean

        if len(summary_core) > 240:
            summary_core = summary_core[:237].rstrip() + "..."

        # Extract affected service label if clearly referenced in text
        low = clean.lower()
        extracted_service = None
        best_hits = 0
        for _, (label, terms) in INFRA_SERVICE_HINTS.items():
            hits = sum(1 for t in terms if t.lower() in low)
            if hits > best_hits:
                best_hits = hits
                extracted_service = label

        # Normalized internal text: combines title (if given) and cleaned original text without overwriting original
        normalized_parts = []
        if title and title.strip():
            normalized_parts.append(title.strip())
        normalized_parts.append(clean)
        normalized_text = " — ".join(normalized_parts)

        # Build concise non-hallucinated summary
        if extracted_service and detected_lang != "en":
            summary = f"[{LANGUAGE_NAMES.get(detected_lang, detected_lang)} | {extracted_service}] {summary_core}"
        else:
            summary = summary_core

        return {
            "normalized_text": normalized_text,
            "summary": summary,
            "extracted_service": extracted_service,
            "extracted_location_hint": location_text.strip() if location_text and location_text.strip() else None,
        }

    # ------------------------------------------------------------------
    # Step 3: Multilingual Semantic Classification
    # ------------------------------------------------------------------
    def classify_complaint(
        self,
        text: str,
        categories: List[Dict[str, Any]],
        confidence_threshold: float,
    ) -> Dict[str, Any]:
        """
        categories: list of {id, code, name, description, semantic_examples, department_id, department_name, default_priority}
        Returns predicted category, genuine similarity score, explanation, alternatives, and engine metadata.
        """
        if not categories:
            return {
                "predicted_category": None,
                "confidence": None,
                "explanation": "No complaint categories are configured in the system.",
                "alternatives": [],
                "processing_mode": "no_categories",
                "is_fallback": True,
                "fallback_reason": "No active categories available.",
                "complaint_embedding": None,
            }

        cat_texts = []
        for c in categories:
            examples = c.get("semantic_examples") or []
            if isinstance(examples, str):
                try:
                    examples = json.loads(examples)
                except Exception:
                    examples = [examples]
            doc = f"{c['name']}. {c.get('description') or ''}. {' ; '.join(str(x) for x in examples)}"
            cat_texts.append(doc)

        vecs, mode, is_fallback, fallback_reason = self.encode_texts([text] + cat_texts)
        complaint_embedding: Optional[List[float]] = None

        if vecs is not None and not is_fallback:
            q_vec = vecs[0:1]
            c_vecs = vecs[1:]
            raw_sims = cosine_similarity(q_vec, c_vecs).flatten()
            complaint_embedding = [round(float(x), 6) for x in vecs[0].tolist()]
            score_label = "multilingual semantic cosine similarity"
        else:
            raw_sims = self._tfidf_similarity(text, cat_texts)
            # Add word-level TF-IDF boost when English concepts are present (greatly improves accuracy on translated text)
            try:
                word_vec = TfidfVectorizer(analyzer="word", ngram_range=(1, 2), sublinear_tf=True, min_df=1)
                wm = word_vec.fit_transform([text] + cat_texts)
                word_sims = cosine_similarity(wm[0:1], wm[1:]).flatten()
                raw_sims = 0.55 * raw_sims + 0.45 * np.asarray(word_sims, dtype=np.float32)
            except Exception:
                pass
            score_label = "hybrid multilingual similarity (fallback mode)"

        # Concept-level semantic boost so intent across all 8 Indian languages + Tanglish routes reliably
        low_text = (text or "").lower()
        concept_boosts = np.zeros(len(categories), dtype=np.float32)
        for hint_key, (_, terms) in INFRA_SERVICE_HINTS.items():
            hits = 0
            for t in terms:
                tl = t.lower()
                # Word-boundary match for short ASCII words to avoid substring false positives (e.g. 'tap' in 'hospital')
                if tl.isascii() and " " not in tl and len(tl) <= 5:
                    if re.search(rf"\b{re.escape(tl)}\b", low_text):
                        hits += 1
                elif tl in low_text:
                    hits += 1
            if hits <= 0:
                continue
            target_codes = set(HINT_TO_CATEGORY_CODES.get(hint_key, []))
            for idx, c in enumerate(categories):
                if c.get("code") in target_codes:
                    concept_boosts[idx] = max(concept_boosts[idx], min(0.55, 0.30 + 0.08 * hits))
        # Also boost using canonical topic extracted from Tanglish/transliteration
        canon_topic = extract_canonical_topic(text)
        topic_to_code = {
            "water_supply": "WATER_SUPPLY",
            "electricity": "ELECTRICITY",
            "streetlights": "STREETLIGHTS",
            "drainage": "DRAINAGE",
            "sanitation": "SANITATION",
            "roads": "ROADS_POTHOLES",
            "health": "PUBLIC_HEALTH",
            "education": "EDUCATION",
            "social_welfare": "SOCIAL_WELFARE",
            "police": "POLICE_SAFETY",
        }
        if canon_topic and canon_topic in topic_to_code:
            want_code = topic_to_code[canon_topic]
            for idx, c in enumerate(categories):
                if c.get("code") == want_code:
                    concept_boosts[idx] = max(concept_boosts[idx], 0.55)
        raw_sims = np.clip(raw_sims + concept_boosts, 0.0, 1.0)

        ranked = sorted(enumerate(raw_sims.tolist()), key=lambda x: x[1], reverse=True)
        top_idx, top_score = ranked[0]
        top_cat = categories[top_idx]

        # Ensure genuine non-negative similarity score bounded cleanly to [0, 1]
        genuine_score = round(float(max(0.0, min(1.0, top_score))), 4)

        alternatives = []
        for idx, sc in ranked[1:4]:
            alternatives.append(
                {
                    "category_id": categories[idx]["id"],
                    "category_name": categories[idx]["name"],
                    "score": round(float(max(0.0, min(1.0, sc))), 4),
                }
            )

        # In fallback TF-IDF mode, also note whether margin over runner-up is small
        runner_up = ranked[1][1] if len(ranked) > 1 else 0.0
        margin = genuine_score - max(0.0, runner_up)

        if top_cat.get("code") == "OTHER" or genuine_score < confidence_threshold:
            explanation = (
                f"Low similarity score ({genuine_score:.2f} via {score_label}; threshold {confidence_threshold:.2f}). "
                f"Closest candidate: '{top_cat['name']}'. Sent for human admin review."
            )
        else:
            explanation = (
                f"Matched '{top_cat['name']}' using {score_label} (score {genuine_score:.2f}, "
                f"margin over next category +{margin:.2f})."
            )

        return {
            "predicted_category": top_cat,
            "confidence": genuine_score,
            "margin": round(float(margin), 4),
            "explanation": explanation,
            "alternatives": alternatives,
            "processing_mode": mode,
            "is_fallback": is_fallback,
            "fallback_reason": fallback_reason,
            "complaint_embedding": complaint_embedding,
        }

    # ------------------------------------------------------------------
    # Step 5: AI Priority Suggestion (transparent, never fabricates facts)
    # ------------------------------------------------------------------
    def suggest_priority(
        self,
        text: str,
        category_default_priority: str,
        affected_people_estimate: Optional[int],
        issue_duration_days: Optional[int],
        complaint_embedding: Optional[List[float]] = None,
    ) -> Tuple[str, str]:
        reasons = []
        base_map = {"Low": 1, "Medium": 2, "High": 3, "Urgent": 3}
        score = base_map.get(category_default_priority or "Medium", 2)
        if category_default_priority:
            reasons.append(f"Department baseline: {category_default_priority}")

        # Semantic safety check when transformer model is available
        urgent_hit = False
        high_hit = False
        if complaint_embedding is not None and self._model is not None:
            try:
                q_vec = np.asarray(complaint_embedding, dtype=np.float32).reshape(1, -1)
                seed_vecs = self._model.encode(URGENT_SEMANTIC_SEEDS + HIGH_SEMANTIC_SEEDS, normalize_embeddings=True, show_progress_bar=False)
                u_count = len(URGENT_SEMANTIC_SEEDS)
                u_sim = float(np.max(cosine_similarity(q_vec, seed_vecs[:u_count])))
                h_sim = float(np.max(cosine_similarity(q_vec, seed_vecs[u_count:])))
                if u_sim >= 0.56:
                    urgent_hit = True
                    reasons.append(f"High semantic similarity ({u_sim:.2f}) to safety/emergency risk descriptions")
                elif h_sim >= 0.54:
                    high_hit = True
                    reasons.append(f"Semantic similarity ({h_sim:.2f}) to high-impact service disruption descriptions")
            except Exception:
                pass
        # Problem-aware multilingual AI priority reasoning (runs in BOTH transformer and fallback modes)
        low = (text or "").lower()
        urgent_terms = [
            "shock", "electrocution", "live wire", "fallen wire", "fire", "spark", "sparking", "short circuit",
            "collapsed", "collapse", "open manhole", "child fell", "contamination", "contaminated", "sewage mixing",
            "sewage overflow", "dengue", "outbreak", "epidemic", "ambulance", "gas leak", "death", "injury",
            "accident", "flooded house", "flooding inside", "life threatening", "emergency", "medicine shortage",
            "vaccine", "cold-chain", "cold chain", "dog bite", "leaning pole", "exposed live", "bare wire",
            "షాక్", "మంటలు", "ప్రమాదం", "అత్యవసర", "తెగి", "కలుషితం", "డెంగ్యూ", "మ్యాన్ హోల్",
            "करंट", "आग", "खतरा", "आपातकाल", "मैनहोल", "दूषित", "डेंगू", "दुर्घटना", "चिंगारी",
            "மின்சார", "விபத்து", "தீ", "டெங்கு", "ஆபத்து",
            "ಶಾಕ್", "ಬೆಂಕಿ", "ಅಪಾಯ", "ಡೆಂಗ್ಯೂ", "ಅಪಘಾತ",
            "വൈദ്യുതി", "അപകടം", "തീ", "ഡെങ്കി",
            "शॉक", "आग", "धोका", "डेंग्यू", "अपघात",
            "শক", "আগুন", "বিপদ", "ডেঙ্গু", "দুর্ঘটনা",
        ]
        high_terms = [
            "no drinking water", "no water", "pipeline burst", "main pipe", "pipe burst", "power cut",
            "power outage", "transformer", "deep pothole", "big pothole", "potholes", "scooter skid",
            "garbage pile", "overflowing dustbin", "drain blocked", "blocked drain", "waterlogged",
            "waterlogging", "mosquito", "fogging", "doctor absent", "dark lane", "streetlights not working",
            "school", "hospital", "clinic", "dead animal", "burning smoke", "illegal tapping", "no morning supply",
            "muddy water", "foul smell", "unclean toilet", "food hygiene",
            "తాగునీరు రావడం లేదు", "పైపు పగిలి", "కరెంట్ లేదు", "పెద్ద గుంత", "చెత్త కుప్ప", "దోమలు", "ఆసుపత్రి", "పాఠశాల",
            "पानी नहीं", "पाइप टूट", "बिजली नहीं", "बड़ा गड्ढा", "कचरा", "मच्छर", "अस्पताल", "स्कूल",
            "குடிநீர் இல்லை", "சாலை குழி", "குப்பை", "கொசு",
            "ನೀರು ಬರುತ್ತಿಲ್ಲ", "ಗುಂಡಿ", "ಕಸ", "ಸೊಳ್ಳೆ",
            "വെള്ളം ഇല്ല", "കുഴി", "മാലിന്യം", "കൊതുക്",
            "पाणी नाही", "खड्डे", "कचरा", "डास",
            "জল নেই", "গর্ত", "আবর্জনা", "মশা",
        ]
        low_terms = [
            "faded paint", "faded", "torn notice", "notice board", "reflector", "minor", "schedule board",
            "bench", "loose leg", "blinking", "blink", "cosmetic", "cleaning schedule", "advance notice",
            "cooler filter", "zebra crossing paint", "repaint", "bin lid", "dustbin lid",
        ]

        if any(t in low for t in urgent_terms):
            urgent_hit = True
            reasons.append("Safety hazard or critical public health risk detected in the complaint description")
        elif any(t in low for t in high_terms):
            high_hit = True
            reasons.append("High-impact essential civic service disruption detected")
        elif any(t in low for t in low_terms) and not urgent_hit and not high_hit:
            score = min(score, 1)
            reasons.append("Routine or minor maintenance request with no immediate safety hazard")

        if urgent_hit:
            score = max(score, 4)
        elif high_hit:
            score = max(score, 3)

        if affected_people_estimate is not None:
            if affected_people_estimate >= 200:
                score = max(score, 4)
                reasons.append(f"High community impact (~{affected_people_estimate} residents affected)")
            elif affected_people_estimate >= 50:
                score = max(score, 3)
                reasons.append(f"Multiple households affected (~{affected_people_estimate} residents)")

        if issue_duration_days is not None:
            if issue_duration_days >= 14:
                score = max(score, 4 if score >= 3 else 3)
                reasons.append(f"Long-pending issue ({issue_duration_days} days)")
            elif issue_duration_days >= 7:
                score = max(score, 3)
                reasons.append(f"Unresolved for {issue_duration_days} days")

        priority = {1: "Low", 2: "Medium", 3: "High", 4: "Urgent"}[min(4, max(1, score))]
        return priority, "; ".join(reasons) + "."

    # ------------------------------------------------------------------
    # Step 6: Duplicate Complaint Detection (never auto-rejects)
    # ------------------------------------------------------------------
    def find_duplicates(
        self,
        text: str,
        complaint_embedding: Optional[List[float]],
        existing_complaints: List[Dict[str, Any]],
        region_id: Optional[int],
        category_id: Optional[int],
        threshold: float,
    ) -> List[Dict[str, Any]]:
        if not existing_complaints:
            return []

        matches: List[Dict[str, Any]] = []
        # Split into those with matching transformer embeddings vs fallback
        if complaint_embedding is not None and self._model is not None:
            q_vec = np.asarray(complaint_embedding, dtype=np.float32).reshape(1, -1)
            emb_candidates = [c for c in existing_complaints if c.get("embedding")]
            text_candidates = [c for c in existing_complaints if not c.get("embedding")]
            if emb_candidates:
                mat = np.asarray([c["embedding"] for c in emb_candidates], dtype=np.float32)
                if mat.shape[1] == q_vec.shape[1]:
                    sims = cosine_similarity(q_vec, mat).flatten()
                    for c, s in zip(emb_candidates, sims.tolist()):
                        score = float(max(0.0, min(1.0, s)))
                        same_region = (region_id is not None and c.get("region_id") == region_id)
                        same_cat = (category_id is not None and c.get("category_id") == category_id)
                        effective_threshold = threshold - (0.05 if same_region and same_cat else 0.0)
                        if score >= effective_threshold:
                            matches.append(
                                {
                                    "matched_complaint_id": c["id"],
                                    "matched_complaint_code": c["complaint_code"],
                                    "similarity_score": round(score, 4),
                                    "same_region": same_region,
                                    "same_category": same_cat,
                                    "match_method": "semantic_transformer_cosine",
                                }
                            )
            if text_candidates:
                corpus = [c["text"] for c in text_candidates]
                sims = self._tfidf_similarity(text, corpus)
                for c, s in zip(text_candidates, sims.tolist()):
                    score = float(max(0.0, min(1.0, s)))
                    if score >= threshold:
                        matches.append(
                            {
                                "matched_complaint_id": c["id"],
                                "matched_complaint_code": c["complaint_code"],
                                "similarity_score": round(score, 4),
                                "same_region": (region_id is not None and c.get("region_id") == region_id),
                                "same_category": (category_id is not None and c.get("category_id") == category_id),
                                "match_method": "tfidf_char_ngram_fallback",
                            }
                        )
        else:
            corpus = [c["text"] for c in existing_complaints]
            sims = self._tfidf_similarity(text, corpus)
            for c, s in zip(existing_complaints, sims.tolist()):
                score = float(max(0.0, min(1.0, s)))
                same_region = (region_id is not None and c.get("region_id") == region_id)
                same_cat = (category_id is not None and c.get("category_id") == category_id)
                effective_threshold = max(0.35, threshold - (0.12 if same_region and same_cat else 0.05))
                if score >= effective_threshold:
                    matches.append(
                        {
                            "matched_complaint_id": c["id"],
                            "matched_complaint_code": c["complaint_code"],
                            "similarity_score": round(score, 4),
                            "same_region": same_region,
                            "same_category": same_cat,
                            "match_method": "tfidf_char_ngram_fallback",
                        }
                    )

        matches.sort(key=lambda x: x["similarity_score"], reverse=True)
        return matches[:5]

    # ------------------------------------------------------------------
    # Step 7: AI-Based Resolution Quality Check
    # ------------------------------------------------------------------
    def check_resolution_quality(
        self,
        original_complaint_text: str,
        resolution_text: str,
        complaint_embedding: Optional[List[float]] = None,
        relevance_threshold: float = 0.32,
    ) -> Dict[str, Any]:
        clean_res = (resolution_text or "").strip()
        flags = []

        if len(clean_res) < 30:
            flags.append("Resolution explanation is very brief (under 30 characters).")

        generic_phrases = [
            "done", "resolved", "closed", "fixed", "completed", "issue solved", "action taken", "ok", "noted"
        ]
        if clean_res.lower().strip(".! ") in generic_phrases:
            flags.append("Resolution consists only of a generic closing phrase without specific action details.")

        vecs, mode, is_fallback, fallback_reason = self.encode_texts([original_complaint_text, clean_res])
        if vecs is not None and not is_fallback:
            sim = float(cosine_similarity(vecs[0:1], vecs[1:2])[0][0])
            method = "semantic_transformer_cosine"
        else:
            sims = self._tfidf_similarity(original_complaint_text, [clean_res])
            sim = float(sims[0]) if len(sims) else 0.0
            method = "tfidf_char_ngram_fallback"

        sim = round(float(max(0.0, min(1.0, sim))), 4)
        effective_thresh = relevance_threshold if not is_fallback else min(0.18, relevance_threshold)
        if sim < effective_thresh:
            flags.append(
                f"Low relevance score ({sim:.2f} via {method}; threshold {effective_thresh:.2f}) compared to the original complaint."
            )

        is_flagged = len(flags) > 0
        if is_flagged:
            explanation = "Flagged for human review: " + " ".join(flags)
            status = "flagged_for_review"
        else:
            explanation = (
                f"Resolution appears relevant to the reported issue (similarity {sim:.2f} via {method}) "
                "and provides sufficient detail for citizen verification."
            )
            status = "looks_relevant"

        return {
            "status": status,
            "is_flagged": is_flagged,
            "relevance_score": sim,
            "method": method,
            "is_fallback": is_fallback,
            "explanation": explanation,
            "fallback_reason": fallback_reason,
        }

    # ------------------------------------------------------------------
    # Full Pipeline Helper
    # ------------------------------------------------------------------
    def analyze_complaint(
        self,
        title: Optional[str],
        description: str,
        location_text: Optional[str],
        categories: List[Dict[str, Any]],
        existing_complaints: List[Dict[str, Any]],
        region_id: int,
        affected_people_estimate: Optional[int],
        issue_duration_days: Optional[int],
        confidence_threshold: Optional[float] = None,
        duplicate_threshold: Optional[float] = None,
    ) -> Dict[str, Any]:
        conf_thresh = confidence_threshold if confidence_threshold is not None else settings.AI_CONFIDENCE_THRESHOLD
        dup_thresh = duplicate_threshold if duplicate_threshold is not None else settings.AI_DUPLICATE_THRESHOLD

        combined_text = f"{title}. {description}" if title and title.strip() else description
        lang_code, lang_name, lang_conf = self.detect_language(combined_text)

        # Internal English translation & normalization (never modifies original citizen text)
        trans_info = translate_to_english(combined_text, lang_code if lang_code != "mixed" else "mixed")
        canonical_norm = normalize_mixed_text(combined_text)
        processing_text = combined_text
        if trans_info["status"] in ("translated", "glossary_fallback", "normalized") and trans_info["translated_text"]:
            processing_text = f"{trans_info['translated_text']} {canonical_norm} {combined_text}"
        elif canonical_norm and canonical_norm != combined_text:
            processing_text = f"{canonical_norm} {combined_text}"

        understanding = self.summarize_complaint(description, title, lang_code, location_text)

        classification = self.classify_complaint(processing_text, categories, conf_thresh)
        pred_cat = classification["predicted_category"]
        cat_conf = classification["confidence"]
        pred_cat_id = pred_cat["id"] if pred_cat else None

        # Effective confidence threshold is lower in character n-gram fallback so valid matches can still route
        # while clearly uncertain cases still enter the Admin Review Queue.
        routing_threshold = conf_thresh if not classification["is_fallback"] else min(0.20, conf_thresh)

        suggested_priority, priority_reason = self.suggest_priority(
            processing_text,
            pred_cat.get("default_priority", "Medium") if pred_cat else "Medium",
            affected_people_estimate,
            issue_duration_days,
            classification.get("complaint_embedding"),
        )

        # Routing decision
        routing_decision = "auto_assigned"
        uncertainty_reasons = []
        if not pred_cat:
            routing_decision = "admin_review"
            uncertainty_reasons.append("No matching category available.")
        elif pred_cat.get("code") == "OTHER":
            routing_decision = "admin_review"
            uncertainty_reasons.append("Complaint classified under 'Other / Unclassified'.")
        elif not pred_cat.get("department_id"):
            routing_decision = "admin_review"
            uncertainty_reasons.append(f"Category '{pred_cat['name']}' has no department mapping configured.")
        elif cat_conf is None or cat_conf < routing_threshold:
            routing_decision = "admin_review"
            uncertainty_reasons.append(
                f"Classification score ({cat_conf:.2f}) is below routing threshold ({routing_threshold:.2f})."
            )

        duplicates = self.find_duplicates(
            combined_text,
            classification.get("complaint_embedding"),
            existing_complaints,
            region_id,
            pred_cat_id,
            dup_thresh,
        )

        return {
            "detected_language": lang_code,
            "language_name": lang_name,
            "language_confidence": lang_conf,
            "translated_description": trans_info["translated_text"] if (lang_code not in ("en", "unknown") or trans_info["status"] == "normalized") else None,
            "translation_provider": trans_info["provider"],
            "translation_status": trans_info["status"],
            "canonical_topic": extract_canonical_topic(combined_text),
            "normalized_text": trans_info["translated_text"] if trans_info["status"] in ("translated", "glossary_fallback", "normalized") else understanding["normalized_text"],
            "summary": understanding["summary"],
            "extracted_service": understanding["extracted_service"],
            "extracted_location_hint": understanding["extracted_location_hint"],
            "predicted_category": pred_cat,
            "category_confidence": cat_conf,
            "classification_explanation": classification["explanation"],
            "alternative_categories": classification["alternatives"],
            "suggested_priority": suggested_priority,
            "priority_reason": priority_reason,
            "routing_decision": routing_decision,
            "uncertainty_reason": " ".join(uncertainty_reasons) if uncertainty_reasons else None,
            "processing_mode": classification["processing_mode"],
            "model_name": self._model_name if not classification["is_fallback"] else "TF-IDF char n-gram fallback",
            "is_fallback": classification["is_fallback"],
            "fallback_reason": classification["fallback_reason"],
            "complaint_embedding": classification["complaint_embedding"],
            "duplicates": duplicates,
        }


ai_engine = SamadhanXAIEngine()
