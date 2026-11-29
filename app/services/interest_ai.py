"""Multi-label interest suggestions from Egyptian Arabic (and English or Franco-Arabic) answers. PURE module.

Two suggesters share one interface, suggest(answers, threshold) -> [Suggestion]:

- LocalSuggester (default, no extra library): a hand-written lexicon of Egyptian Arabic, English and Franco-Arabic
  stems per category, with Arabic normalisation (alef forms, ta marbuta, alef maqsura, diacritics, tatweel), common
  prefixes stripped (و، ف، ب، ل، ك، ال), simple negation handling ("مش", "مبحبش", "مليش في" ...), multiple-choice
  answers mapped to categories, and character 3-gram similarity to short category descriptions for words the lexicon
  does not know.
- EmbeddingSuggester (optional): a multilingual sentence-embedding model compared with the same category
  descriptions. It is used only when INTEREST_MODEL = "embedding" AND the library is installed; otherwise the app
  falls back to LocalSuggester (get_suggester).

Every suggestion carries a confidence in [0, 1] and a short snippet of the user's own words. Below the threshold
the suggester ABSTAINS (no suggestion). Suggestions are never used for matching until the user accepts them.

`keyword_only` (KeywordBaseline) is the simple baseline used in evaluation/interests: exact lexicon hits only.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass

# category key -> (interest name in the app, description used by the n-gram and embedding models)
CATEGORIES = {
    "sports": ("Sports", "رياضة كورة ماتش جيم تمرين جري سباحة بادل sports football gym running"),
    "music": ("Music", "مزيكا موسيقى أغاني غنا عود جيتار مهرجانات حفلة music songs concerts"),
    "films": ("Movies", "أفلام فيلم سينما مسلسلات مسلسل نتفليكس انمي movies films series cinema"),
    "reading": ("Reading", "قراية قراءة كتب كتاب روايات رواية مكتبة reading books novels"),
    "travel": ("Travel", "سفر رحلة رحلات أسافر سياحة بلاد الساحل دهب travel trips"),
    "photography": ("Photography", "تصوير صور كاميرا فوتوغرافيا لقطة photography camera photos"),
    "cooking": ("Cooking", "طبخ أكل وصفة وصفات مطبخ حلويات أطبخ cooking recipes food"),
    "gaming": ("Gaming", "ألعاب جيمز بلايستيشن فيفا ببجي جيمنج gaming video games playstation"),
    "nature": ("Nature & hiking", "طبيعة هايكنج جبل جبال تخييم كامبينج بحر صحرا nature hiking camping"),
    "arts": ("Art & drawing", "رسم فن لوحة لوحات ألوان خط عربي تصميم art drawing painting"),
    "technology": ("Technology", "تكنولوجيا برمجة كمبيوتر موبايلات ذكاء اصطناعي تطبيقات technology programming AI"),
    "entrepreneurship": ("Entrepreneurship", "بيزنس مشروع شركة ستارت اب تسويق استثمار business startup marketing"),
}

# Stems after normalisation. "=x" means the whole word must be x (to avoid clashes such as "جيم" in "جيمز").
LEXICON = {
    "sports": ["رياض", "كوره", "كورة", "ماتش", "ماتشات", "=جيم", "الجيم", "جيمنازيوم", "تمرين", "تمارين", "بتمرن",
               "اتمرن", "جري", "بجري", "سباح", "بادل", "تنس", "سكواش", "باسكت", "فوتبول", "football", "gym", "sport",
               "running", "padel", "الدوري", "الاهلي", "الزمالك", "ليفربول", "برشلونه", "صلاح", "بلياردو",
               "يوجا", "yoga", "دراجه", "بسكلته", "كاراتيه", "ملاكم", "kora", "match", "fitness", "ماراثون"],
    "music": ["مزيك", "موسيق", "اغاني", "اغنيه", "اغنية", "غنا", "بغني", "=عود", "جيتار", "بيانو", "مهرجان", "حفله",
              "حفلات", "كونسرت", "ويجز", "منير", "ام كلثوم", "عمرو دياب", "تامر", "راب", "music", "song", "guitar",
              "piano", "concert", "playlist", "بلاي ليست", "سبوتيفاي", "spotify", "مزيكا", "ديجي", "انغام", "طرب"],
    "films": ["فيلم", "افلام", "سينم", "مسلسل", "نتفليكس", "netflix", "انمي", "انيمي", "anime", "movie", "film",
              "series", "مشهد", "مخرج", "ممثل", "كارتون", "شاهد", "سيريز", "تريلر", "مارفل", "marvel", "دراما"],
    "reading": ["قراي", "قراءه", "قراءة", "اقرا", "بقرا", "كتاب", "=كتب", "الكتب", "روايه", "رواية", "روايات", "مكتبه", "اشعار",
                "reading", "book", "novel", "كيندل", "kindle", "مقالات", "فلسف", "ادب", "نجيب محفوظ"],
    "travel": ["سفر", "سافر", "اسافر", "بسافر", "رحله", "رحلة", "رحلات", "سياح", "الساحل", "ساحل", "دهب", "سيوه",
               "اسكندري", "الغردقه", "شرم", "بلاد", "بلد جديد", "مطار", "travel", "trip", "backpack", "فيزا",
               "اكتشف اماكن", "اماكن جديده", "مكان حلو", "مدن"],
    "photography": ["تصوير", "بصور", "اصور", "=صور", "الصور", "كاميرا", "كاميره", "لقطه", "لقطة", "فوتوغراف", "photograph",
                    "camera", "photo", "عدسه", "lens", "فلوج", "vlog"],
    "cooking": ["طبخ", "اطبخ", "بطبخ", "وصفه", "وصفة", "وصفات", "مطبخ", "حلويات", "اكله", "اكلة", "اكلات", "خبز",
                "بخبز", "شيف", "cooking", "recipe", "bake", "كيك", "محشي", "كشري", "مكرونه", "food", "الاكل", "=اكل"],
    "gaming": ["العاب", "لعبه", "لعبة", "جيمز", "جيمنج", "gaming", "game", "بلايستيشن", "بلاي ستيشن", "playstation",
               "ps5", "ps4", "فيفا", "fifa", "ببجي", "pubg", "فورتنايت", "xbox", "اكس بوكس", "ستيم", "steam",
               "فالورانت", "valorant", "ماينكرافت", "minecraft", "جيم بلاي"],
    "nature": ["طبيع", "هايكنج", "هايك", "hiking", "hike", "جبل", "جبال", "تخييم", "كامبينج", "camping", "بحر",
               "صحرا", "صحراء", "شجر", "زرع", "نباتات", "الفيوم", "وادي", "شروق", "غروب", "نجوم", "nature",
               "البحر الاحمر", "سنوركل", "غطس", "diving"],
    "arts": ["رسم", "برسم", "ارسم", "=فن", "فنون", "لوحه", "لوحة", "لوحات", "الوان", "خط عربي", "تصميم", "جرافيك",
             "art", "drawing", "paint", "design", "متحف", "معارض", "معرض", "خزف", "نحت", "كروشيه", "اشغال يدويه",
             "مسرح", "رقص"],
    "technology": ["تكنولوج", "برمج", "كود", "كودينج", "coding", "code", "programming", "كمبيوتر", "لابتوب",
                   "موبايلات", "ذكاء اصطناعي", "الذكاء الاصطناعي", "=ai", "تطبيق", "تطبيقات", "app", "tech",
                   "روبوت", "روبوتات", "هاردوير", "سوفتوير", "بايثون", "python", "داتا", "data", "chatgpt",
                   "شات جي بي تي", "انترنت", "جادجت", "gadget", "ابل", "اندرويد"],
    "entrepreneurship": ["بيزنس", "business", "مشروع", "مشاريع", "شركه", "ستارت اب", "startup", "start up",
                         "تسويق", "marketing", "استثمار", "invest", "ريادة", "رياده", "براند", "brand", "بيع",
                         "تجاره", "تجارة", "مكسب", "فريلانس", "freelance", "عميل", "عملاء"],
}

# Multiple-choice answers that point to categories (question key -> choice -> categories).
CHOICE_CATEGORIES = {
    "free_day": {"outdoors": ["nature", "sports"], "explore": ["travel"], "create": ["arts", "cooking"],
                 "screen": ["films", "gaming"], "build": ["technology", "entrepreneurship"], "read": ["reading"]},
    "video": {"sports": ["sports"], "music": ["music"], "film": ["films"], "food": ["cooking"],
              "travel": ["travel"], "tech": ["technology"], "games": ["gaming"], "art": ["arts"],
              "nature": ["nature"], "business": ["entrepreneurship"], "photos": ["photography"],
              "books": ["reading"]},
}

NEGATIONS = {"مش", "مو", "لا", "ما", "مبحبش", "مليش", "بكره", "بكرهه", "مابحبش", "مهتمش", "مبطيقش", "not", "dont",
             "don't", "never", "hate", "مستحيل", "ملوش", "مبقتش"}
PREFIXES = ("وبال", "فال", "بال", "وال", "لل", "ال", "و", "ف", "ب", "ل", "ك")
_DIACRITICS = re.compile(r"[ً-ْٰـ]")
_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
WEIGHTS = {"choice": 0.8, "keyword": 0.7, "keyword_extra": 0.4, "ngram_max": 0.5}
NGRAM_MIN_SIM = 0.18
SNIPPET_WORDS = 4
MODEL_NAMES = {"local": "local-lexicon-ngram-v1", "keyword": "keyword-baseline-v1"}


def normalize(text: str | None) -> str:
    text = _DIACRITICS.sub("", (text or "").casefold())
    text = (text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ٱ", "ا")
            .replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي"))
    return " ".join(_PUNCT.sub(" ", text).split())


def _strip_prefix(token: str) -> list[str]:
    forms = [token]
    for prefix in PREFIXES:
        if token.startswith(prefix) and len(token) - len(prefix) >= 2:
            forms.append(token[len(prefix):])
    return forms


def _is_negation(token: str) -> bool:
    # Egyptian negation circumfix: ma-...-sh (مبحبش، مبلعبش، مبقراش)
    return token in NEGATIONS or (len(token) >= 4 and token.startswith("م") and token.endswith("ش"))


_NORMALIZED_LEXICON = {cat: [(stem.startswith("="), normalize(stem.lstrip("="))) for stem in stems]
                       for cat, stems in LEXICON.items()}


@dataclass
class Suggestion:
    category: str
    interest_name: str
    confidence: float
    snippet: str
    evidence: list[str]


def _snippet(original_tokens: list[str], index: int, length: int = 1) -> str:
    start, end = max(0, index - SNIPPET_WORDS), min(len(original_tokens), index + length + SNIPPET_WORDS)
    text = " ".join(original_tokens[start:end])
    return ("… " if start > 0 else "") + text + (" …" if end < len(original_tokens) else "")


def _keyword_hits(text: str, use_negation: bool = True) -> dict[str, list[tuple[int, int]]]:
    """category -> [(token index, length in tokens)] of lexicon hits in one answer."""
    tokens = normalize(text).split()
    hits: dict[str, list[tuple[int, int]]] = {}
    for category, stems in _NORMALIZED_LEXICON.items():
        for exact, stem in stems:
            parts = stem.split()
            for i in range(len(tokens) - len(parts) + 1):
                window = tokens[i:i + len(parts)]
                if len(parts) == 1:
                    forms = _strip_prefix(window[0])
                    ok = any(f == stem for f in forms) if exact else any(f.startswith(stem) for f in forms)
                else:
                    ok = " ".join(window[:-1]) == " ".join(parts[:-1]) and window[-1].startswith(parts[-1]) \
                        or any(" ".join([f] + window[1:]).startswith(stem) for f in _strip_prefix(window[0]))
                if not ok:
                    continue
                if use_negation and any(_is_negation(t) for t in tokens[max(0, i - 3):i]):
                    continue
                hits.setdefault(category, []).append((i, len(parts)))
    return hits


def _ngrams(text: str, n: int = 3) -> Counter:
    padded = f" {normalize(text)} "
    return Counter(padded[i:i + n] for i in range(len(padded) - n + 1))


def _cosine(a: Counter, b: Counter) -> float:
    dot = sum(v * b.get(k, 0) for k, v in a.items())
    norm = math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values()))
    return dot / norm if norm else 0.0


_PROTOTYPES = {cat: _ngrams(desc) for cat, (_, desc) in CATEGORIES.items()}


def _combine(weights: list[float]) -> float:
    product = 1.0
    for w in weights:
        product *= 1 - max(0.0, min(1.0, w))
    return round(1 - product, 4)


class LocalSuggester:
    name = MODEL_NAMES["local"]

    def __init__(self, use_ngrams: bool = True, use_negation: bool = True, use_choices: bool = True):
        self.use_ngrams, self.use_negation, self.use_choices = use_ngrams, use_negation, use_choices

    def scores(self, answers: list[dict]) -> dict[str, tuple[float, str, list[str]]]:
        """category -> (confidence, snippet, evidence) before the threshold."""
        weights: dict[str, list[float]] = {}
        snippets: dict[str, str] = {}
        evidence: dict[str, list[str]] = {}
        for answer in answers:
            key, choice, text = answer.get("question_key"), answer.get("choice"), answer.get("text") or ""
            if self.use_choices and choice:
                for category in CHOICE_CATEGORIES.get(key, {}).get(choice, []):
                    weights.setdefault(category, []).append(WEIGHTS["choice"])
                    snippets.setdefault(category, answer.get("choice_label") or choice)
                    evidence.setdefault(category, []).append(f"choice:{key}={choice}")
            if not text.strip():
                continue
            original = text.split()
            for category, hits in _keyword_hits(text, self.use_negation).items():
                for n, (index, length) in enumerate(hits):
                    weights.setdefault(category, []).append(WEIGHTS["keyword"] if n == 0 else WEIGHTS["keyword_extra"])
                    evidence.setdefault(category, []).append(f"keyword:{key}")
                index, length = hits[0]
                if index + length <= len(original):
                    snippets.setdefault(category, _snippet(original, index, length))
            if self.use_ngrams:
                grams = _ngrams(text)
                for category, proto in _PROTOTYPES.items():
                    similarity = _cosine(grams, proto)
                    if similarity >= NGRAM_MIN_SIM:
                        weights.setdefault(category, []).append(min(WEIGHTS["ngram_max"], similarity * 1.5))
                        snippets.setdefault(category, " ".join(original[:2 * SNIPPET_WORDS + 1]))
                        evidence.setdefault(category, []).append(f"ngram:{key}:{similarity:.2f}")
        return {c: (_combine(w), snippets.get(c, ""), evidence.get(c, [])) for c, w in weights.items()}

    def suggest(self, answers: list[dict], threshold: float) -> list[Suggestion]:
        out = [Suggestion(c, CATEGORIES[c][0], conf, snippet[:200], ev)
               for c, (conf, snippet, ev) in self.scores(answers).items() if conf >= threshold]
        return sorted(out, key=lambda s: (-s.confidence, s.category))


class KeywordBaseline(LocalSuggester):
    """The simple baseline: exact lexicon hits in free text only (no negation, no n-grams, no choices)."""
    name = MODEL_NAMES["keyword"]

    def __init__(self):
        super().__init__(use_ngrams=False, use_negation=False, use_choices=False)


class EmbeddingSuggester:
    """Optional: cosine similarity between a multilingual sentence embedding of each answer and of each category
    description. Needs the `sentence-transformers` package and its model files (not app requirements)."""

    def __init__(self, model_name: str, model=None):
        if model is None:
            from sentence_transformers import SentenceTransformer  # optional, guarded by get_suggester
            model = SentenceTransformer(model_name)
        self.model, self.name = model, f"embedding:{model_name.split('/')[-1]}"
        self.categories = list(CATEGORIES)
        self.category_vectors = self._encode([CATEGORIES[c][1] for c in self.categories])

    def _encode(self, texts):
        return [list(map(float, v)) for v in self.model.encode(texts, normalize_embeddings=True)]

    def scores(self, answers: list[dict]) -> dict[str, tuple[float, str, list[str]]]:
        texts = [a.get("text") or "" for a in answers if (a.get("text") or "").strip()]
        out: dict[str, tuple[float, str, list[str]]] = {}
        if texts:
            vectors = self._encode(texts)
            for text, vector in zip(texts, vectors):
                for category, cvec in zip(self.categories, self.category_vectors):
                    sim = sum(x * y for x, y in zip(vector, cvec))
                    conf = max(0.0, min(1.0, (sim - 0.15) / 0.45))  # map cosine 0.15..0.60 to 0..1
                    if conf > out.get(category, (0.0,))[0]:
                        out[category] = (round(conf, 4), " ".join(text.split()[:2 * SNIPPET_WORDS + 1]),
                                         [f"embedding:{sim:.2f}"])
        for answer in answers:  # explicit multiple-choice answers are used the same way as the local model
            for category in CHOICE_CATEGORIES.get(answer.get("question_key"), {}).get(answer.get("choice"), []):
                conf, snippet, ev = out.get(category, (0.0, "", []))
                out[category] = (_combine([conf, WEIGHTS["choice"]]), snippet or answer.get("choice_label") or "",
                                 ev + ["choice"])
        return out

    def suggest(self, answers: list[dict], threshold: float) -> list[Suggestion]:
        out = [Suggestion(c, CATEGORIES[c][0], conf, snippet[:200], ev)
               for c, (conf, snippet, ev) in self.scores(answers).items() if conf >= threshold]
        return sorted(out, key=lambda s: (-s.confidence, s.category))


_embedding_cache: dict[str, object] = {}


def get_suggester(kind: str = "local", model_name: str | None = None):
    """The configured suggester. "embedding" falls back to the local model when the optional package or its model
    files are not available, so the questionnaire always works offline."""
    if kind == "embedding" and model_name:
        if model_name not in _embedding_cache:
            try:
                _embedding_cache[model_name] = EmbeddingSuggester(model_name)
            except Exception:  # noqa: BLE001  (ImportError, missing model files, no network: use the fallback)
                _embedding_cache[model_name] = None
        if _embedding_cache[model_name] is not None:
            return _embedding_cache[model_name]
    return LocalSuggester()
