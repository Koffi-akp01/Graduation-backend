"""
Service de détection de plagiat et de contenu généré par IA.
Utilise une analyse statistique pure Python + scikit-learn pour la similarité.
"""
import re
from collections import Counter


# ── Extraction de texte ────────────────────────────────────────────────────

def extract_text(file_field) -> str:
    """Extrait le texte d'un champ FileField Django (PDF ou texte)."""
    try:
        file_field.seek(0)
        raw = file_field.read()
    except Exception:
        return ""

    # Essai PyPDF2 pour les vrais PDF
    if raw[:4] == b'%PDF':
        try:
            import PyPDF2
            import io
            reader = PyPDF2.PdfReader(io.BytesIO(raw))
            pages = [page.extract_text() or "" for page in reader.pages]
            text = "\n".join(pages)
            return _clean(text)
        except Exception:
            pass

    # Fallback : décodage UTF-8 / latin-1
    for enc in ('utf-8', 'latin-1', 'cp1252'):
        try:
            text = raw.decode(enc, errors='ignore')
            return _clean(text)
        except Exception:
            continue
    return ""


def _clean(text: str) -> str:
    text = re.sub(r'[^\x20-\x7EÀ-ÿ\n\t]', ' ', text)
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


# ── Utilitaires texte ──────────────────────────────────────────────────────

def get_words(text: str) -> list[str]:
    return re.findall(r'\b[a-zA-ZÀ-ÿ]{3,}\b', text.lower())


def get_sentences(text: str) -> list[str]:
    sents = re.split(r'[.!?]+', text)
    return [s.strip() for s in sents if len(s.split()) >= 4]


def get_ngrams(words: list[str], n: int) -> set[tuple]:
    return {tuple(words[i:i+n]) for i in range(len(words) - n + 1)}


# ── Détection IA ───────────────────────────────────────────────────────────

_AI_PHRASES = [
    # Français
    'en conclusion', 'il convient de noter', 'de plus', 'par ailleurs',
    'il est important de', 'cela dit', 'en outre', 'néanmoins',
    'dans un premier temps', 'dans un second temps', 'à cet égard',
    'il faut souligner', 'on peut observer', 'comme mentionné',
    'ainsi que', 'à titre d\'exemple',
    # Anglais
    'furthermore', 'moreover', 'in conclusion', 'it is worth noting',
    'it should be noted', 'in summary', 'to sum up', 'as mentioned',
]


def analyse_ai(text: str) -> dict:
    words = get_words(text)
    sentences = get_sentences(text)

    if len(words) < 50 or not sentences:
        return {'score': 0, 'label': 'Non analysable', 'metrics': {}}

    # Métrique 1 : uniformité des longueurs de phrases (IA = faible variance)
    lens = [len(s.split()) for s in sentences]
    mean = sum(lens) / len(lens)
    variance = sum((l - mean) ** 2 for l in lens) / len(lens)
    uniformite = max(0.0, 1.0 - min(variance / 60.0, 1.0))

    # Métrique 2 : présence de formules IA
    phrase_count = sum(1 for p in _AI_PHRASES if p in text.lower())
    phrase_score = min(phrase_count / 6.0, 1.0)

    # Métrique 3 : richesse du vocabulaire (TTR sur fenêtre glissante de 200 mots)
    windows = [words[i:i+200] for i in range(0, len(words) - 200, 100)] or [words]
    avg_ttr = sum(len(set(w)) / len(w) for w in windows) / len(windows)
    # IA tend à avoir un TTR modéré-élevé et stable → inversé : faible variance TTR = IA
    ttr_score = avg_ttr  # 0 = pauvre, 1 = riche; IA ~0.6–0.8

    # Métrique 4 : uniformité des paragraphes
    paragraphs = [p.strip() for p in text.split('\n\n') if len(p.split()) > 5]
    if len(paragraphs) > 1:
        plens = [len(p.split()) for p in paragraphs]
        pmean = sum(plens) / len(plens)
        pvar = sum((l - pmean) ** 2 for l in plens) / len(plens)
        para_uniformite = max(0.0, 1.0 - min(pvar / 300.0, 1.0))
    else:
        para_uniformite = 0.5

    # Score final pondéré (0–100, 100 = très probablement IA)
    score = (
        uniformite    * 0.35 +
        phrase_score  * 0.25 +
        para_uniformite * 0.25 +
        (ttr_score - 0.3) / 0.7 * 0.15  # normalise TTR 0.3–1.0 → 0–1
    ) * 100
    score = max(0.0, min(100.0, score))

    if score < 25:
        label = 'Probablement humain'
    elif score < 55:
        label = 'Mixte / Assisté par IA'
    else:
        label = 'Probablement généré par IA'

    return {
        'score': round(score, 1),
        'label': label,
        'metrics': {
            'uniformite_phrases':      round(uniformite * 100, 1),
            'formules_ia_detectees':   phrase_count,
            'richesse_vocabulaire_pct': round(avg_ttr * 100, 1),
            'uniformite_paragraphes':  round(para_uniformite * 100, 1),
        },
    }


# ── Détection de plagiat ───────────────────────────────────────────────────

def analyse_plagiat(text: str, corpus: list[tuple]) -> dict:
    """
    Compare `text` contre `corpus` (liste de (id, titre, texte)).
    Utilise la similarité cosinus TF-IDF si scikit-learn est disponible,
    sinon Jaccard sur trigrammes.
    """
    words = get_words(text)
    if len(words) < 30:
        return {'score': 0, 'label': 'Document trop court', 'matches': []}

    matches = []

    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity
        import numpy as np

        corpus_texts = [c[2] for c in corpus]
        if not corpus_texts:
            return {'score': 0, 'label': 'Aucun document de référence', 'matches': []}

        vect = TfidfVectorizer(
            ngram_range=(1, 3),
            min_df=1,
            sublinear_tf=True,
            analyzer='word',
        )
        all_texts = [text] + corpus_texts
        tfidf = vect.fit_transform(all_texts)
        sims = cosine_similarity(tfidf[0:1], tfidf[1:])[0]

        for i, (doc_id, titre, _) in enumerate(corpus):
            sim_pct = float(sims[i]) * 100
            if sim_pct > 8:
                matches.append({'doc_id': doc_id, 'titre': titre, 'similarite': round(sim_pct, 1)})

    except ImportError:
        # Fallback Jaccard
        target3 = get_ngrams(words, 3)
        target5 = get_ngrams(words, 5)
        for doc_id, titre, other_text in corpus:
            other = get_words(other_text)
            o3 = get_ngrams(other, 3)
            o5 = get_ngrams(other, 5)
            u3 = len(target3 | o3)
            sim3 = len(target3 & o3) / u3 if u3 else 0
            u5 = len(target5 | o5)
            sim5 = len(target5 & o5) / u5 if u5 else 0
            sim_pct = (sim3 * 0.4 + sim5 * 0.6) * 100
            if sim_pct > 8:
                matches.append({'doc_id': doc_id, 'titre': titre, 'similarite': round(sim_pct, 1)})

    matches.sort(key=lambda x: x['similarite'], reverse=True)
    max_sim = matches[0]['similarite'] if matches else 0

    if max_sim < 15:
        label = 'Aucun plagiat détecté'
    elif max_sim < 30:
        label = 'Similarités mineures'
    elif max_sim < 50:
        label = 'Plagiat probable'
    else:
        label = 'Plagiat avéré'

    return {
        'score':   max_sim,
        'label':   label,
        'matches': matches[:5],
    }
