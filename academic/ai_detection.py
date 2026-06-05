"""
ai_detection.py — v2
Détection de plagiat et de contenu généré par IA.

Améliorations v2 vs v1 :
  1. Extraction  : pdfminer.six (prioritaire, meilleure mise en page), support DOCX natif
                   (sans dépendance externe), détection PDF scanné avec avertissement.
  2. Détection IA : 6 métriques (burstiness CV, formules, répétition 4-grammes, uniformité
                   paragraphes, TTR corrigé, uniformité ponctuation), calibration texte
                   académique pour réduire les faux positifs.
  3. Plagiat     : comparaison par chunks 500-mots (plagiat localisé), n-grammes de
                   caractères (paraphrase légère), suppression mots vides, fallback Jaccard
                   enrichi avec chunks.
"""
import re
import math
from collections import Counter


# ─────────────────────────────────────────────────────────────────────────────
# CONSTANTES
# ─────────────────────────────────────────────────────────────────────────────

# Mots vides français (les ~110 plus fréquents)
_FR_STOPWORDS = {
    'le','la','les','un','une','des','du','de','en','et','est','au','aux','ce',
    'qui','que','il','elle','ils','elles','nous','vous','on','se','sa','son',
    'ses','leur','leurs','je','tu','me','te','lui','ne','pas','plus','par',
    'sur','sous','dans','avec','sans','pour','entre','après','avant','depuis',
    'pendant','comme','mais','ou','donc','ni','car','si','tout','tous','très',
    'bien','aussi','même','ainsi','puis','alors','dont','ceux','peu','encore',
    'toujours','déjà','peut','doit','fait','ont','sont','sera','été','cette',
    'cet','ici','là','avoir','être','faire','lors','lequel','laquelle','afin',
    'quel','quelle','quels','quelles','aucun','aucune','autre','autres','chaque',
    'quelque','quelques','tant','tel','telle','tels','telles','quand','comment',
    'pourquoi','trois','deux','lors','dont','car','nan','non','oui','lors',
}

# Marqueurs discursifs caractéristiques des LLMs (liste étendue v2)
_AI_PHRASES = [
    # Français — transitions overused par les LLMs
    'en conclusion','il convient de noter','de plus','par ailleurs',
    'il est important de','cela dit','en outre','néanmoins',
    'dans un premier temps','dans un second temps','à cet égard',
    'il faut souligner','on peut observer','comme mentionné',
    'ainsi que','à titre d\'exemple','il est à noter','en définitive',
    'il convient de souligner','cela étant dit','de même',
    'à cet effet','en ce sens','il ressort que','dans cette optique',
    'force est de constater','à titre indicatif','en tout état de cause',
    'il y a lieu de','il apparaît que','on notera que','à ce titre',
    'il est essentiel de','premièrement','deuxièmement','troisièmement',
    'enfin et surtout','en résumé','pour conclure','pour terminer',
    'en somme','tout d\'abord','ensuite','finalement','de surcroît',
    # Anglais
    'furthermore','moreover','in conclusion','it is worth noting',
    'it should be noted','in summary','to sum up','as mentioned',
    'it is important to','that being said','in addition','however',
    'on the other hand','in this context','it can be observed',
    'as previously mentioned','needless to say','first and foremost',
    'last but not least','to begin with','in light of',
]

# Termes académiques/techniques → calibration anti-faux-positifs
_ACADEMIC_KEYWORDS = {
    'algorithme','méthode','protocole','figure','tableau','équation','modèle',
    'résultat','analyse','données','système','architecture','implémentation',
    'expérience','mesure','valeur','paramètre','configuration','évaluation',
    'performance','précision','rappel','réseau','neurone','classification',
    'régression','apprentissage','dataset','benchmark','chapitre','section',
    'annexe','référence','bibliographie','introduction','conclusion',
    'méthodologie','hypothèse','variable','corrélation','test','validation',
    'framework','prototype','module','interface','base de données','requête',
    'processus','diagramme','schema','requête','fonction','classe','objet',
    'serveur','client','api','protocole','réseau','socket','thread','cache',
    'complexité','logarithmique','polynomial','linéaire','quadratique',
}

# Seuil de mots par page en dessous duquel un PDF est considéré scanné
_SCANNED_WORDS_PER_PAGE = 40

# Paramètres de chunking pour le plagiat
_CHUNK_SIZE   = 500   # mots par chunk
_CHUNK_STEP   = 250   # pas de la fenêtre glissante (chevauchement 50 %)
_MATCH_THRESH = 8.0   # % minimum pour signaler une similarité


# ─────────────────────────────────────────────────────────────────────────────
# EXTRACTION DE TEXTE
# ─────────────────────────────────────────────────────────────────────────────

def extract_text(file_field) -> tuple:
    """
    Extrait le texte brut d'un fichier Django FileField.
    Supporte : PDF natif, DOCX (.docx), texte brut (UTF-8 / latin-1).

    Retourne (texte_nettoyé: str, avertissement: str | None).
    L'avertissement est non-None si le fichier est partiellement ou totalement scanné.
    """
    try:
        file_field.seek(0)
        raw = file_field.read()
    except Exception:
        return '', 'Impossible de lire le fichier.'

    # ── DOCX (signature ZIP = b'PK') ──────────────────────────────────────────
    if raw[:2] == b'PK':
        try:
            import zipfile, io
            from xml.etree import ElementTree as ET
            zf = zipfile.ZipFile(io.BytesIO(raw))
            if 'word/document.xml' in zf.namelist():
                xml_bytes = zf.read('word/document.xml').decode('utf-8', errors='ignore')
                root = ET.fromstring(xml_bytes)
                ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
                parts = [node.text or '' for node in root.findall('.//w:t', ns)]
                return _clean(' '.join(parts)), None
        except Exception:
            pass

    # ── PDF ───────────────────────────────────────────────────────────────────
    if raw[:4] == b'%PDF':
        text, pages = _extract_pdf(raw)

        if not text.strip():
            return '', (
                'PDF probablement scanné — aucun texte sélectionnable détecté. '
                'Soumettez un PDF natif (texte sélectionnable) ou un fichier DOCX '
                'pour une analyse complète.'
            )

        cleaned = _clean(text)
        nb_words = len(get_words(cleaned))
        warn = None
        if pages > 0 and nb_words / pages < _SCANNED_WORDS_PER_PAGE:
            warn = (
                f'PDF partiellement scanné ({nb_words} mots extraits pour {pages} page(s), '
                f'soit {nb_words // max(pages, 1)} mots/page). '
                "L'analyse portera sur le texte disponible mais peut être incomplète."
            )
        return cleaned, warn

    # ── Texte brut ────────────────────────────────────────────────────────────
    for enc in ('utf-8', 'latin-1', 'cp1252'):
        try:
            return _clean(raw.decode(enc, errors='ignore')), None
        except Exception:
            continue

    return '', 'Format de fichier non reconnu (ni PDF, ni DOCX, ni texte).'


def _extract_pdf(raw: bytes) -> tuple:
    """
    Tente d'extraire le texte d'un PDF brut.
    Essaie pdfminer.six en premier (meilleur pour mises en page complexes),
    puis PyPDF2 en fallback.
    Retourne (texte: str, nb_pages: int).
    """
    # Tentative 1 : pdfminer.six
    try:
        from pdfminer.high_level import extract_text as _pm_extract
        from pdfminer.layout import LAParams
        import io
        params = LAParams(char_margin=2.0, word_margin=0.1, detect_vertical=False)
        text = _pm_extract(io.BytesIO(raw), laparams=params) or ''
        if text.strip():
            pages = max(1, text.count('\f') + 1)
            return text, pages
    except ImportError:
        pass
    except Exception:
        pass

    # Tentative 2 : PyPDF2 (fallback)
    try:
        import PyPDF2
        import io
        reader = PyPDF2.PdfReader(io.BytesIO(raw))
        pages  = len(reader.pages)
        text   = '\n'.join(p.extract_text() or '' for p in reader.pages)
        return text, pages
    except Exception:
        pass

    return '', 0


def _clean(text: str) -> str:
    """Supprime les caractères non imprimables et normalise les espaces."""
    text = re.sub(r'[^\x20-\x7EÀ-ÿ\n\t]', ' ', text)
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


# ─────────────────────────────────────────────────────────────────────────────
# UTILITAIRES TEXTE
# ─────────────────────────────────────────────────────────────────────────────

def get_words(text: str) -> list:
    """Tous les mots (3+ caractères), en minuscules."""
    return re.findall(r'\b[a-zA-ZÀ-ÿ]{3,}\b', text.lower())


def get_words_content(text: str) -> list:
    """Mots significatifs uniquement : filtre les mots vides français."""
    return [w for w in get_words(text) if w not in _FR_STOPWORDS]


def get_sentences(text: str) -> list:
    """Phrases d'au moins 4 mots (séparées par .!?)."""
    sents = re.split(r'[.!?]+', text)
    return [s.strip() for s in sents if len(s.split()) >= 4]


def get_ngrams(words: list, n: int) -> set:
    """Ensemble des n-grammes de mots."""
    return {tuple(words[i:i+n]) for i in range(len(words) - n + 1)}


def _cv(values: list) -> float:
    """
    Coefficient de variation (σ/μ).
    Mesure de dispersion relative, plus robuste que la variance brute.
    Retourne 0 si la moyenne est quasi-nulle.
    """
    if not values:
        return 0.0
    mean = sum(values) / len(values)
    if mean < 0.5:
        return 0.0
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    return math.sqrt(variance) / mean


def _is_academic_text(words: list) -> bool:
    """
    Retourne True si le texte contient suffisamment de termes académiques/techniques.
    Sert à calibrer la détection IA et réduire les faux positifs sur des rapports structurés.
    """
    content_set = set(words)
    return len(content_set & _ACADEMIC_KEYWORDS) >= 8


# ─────────────────────────────────────────────────────────────────────────────
# DÉTECTION IA — v2
# ─────────────────────────────────────────────────────────────────────────────

def analyse_ai(text: str) -> dict:
    """
    Analyse si le texte est probablement généré par IA.
    Score 0–100 (100 = très probablement IA).

    6 métriques pondérées :
      M1 (25%) Burstiness inversé — CV longueurs de phrases.
               Texte humain = fort CV (0.40–0.80) ; IA = faible CV (0.10–0.30).
               Utilise le coefficient de variation (σ/μ) plutôt que la variance brute
               pour être indépendant de la longueur moyenne des phrases.
      M2 (20%) Formules discursives IA — liste étendue de 45 marqueurs.
      M3 (20%) Répétition de 4-grammes — taux de structures qui se répètent.
               Les LLMs recyclent souvent des tournures syntaxiques.
      M4 (15%) Uniformité des paragraphes — faible CV longueurs = IA probable.
      M5 (12%) Richesse du vocabulaire (TTR) — normalisé correctement (v1 avait un bug).
      M6 ( 8%) Uniformité de la ponctuation — IA utilise les virgules/tirets uniformément.

    Calibration : si texte académique/technique détecté, réduit la pénalité de burstiness
    (les textes structurés ont naturellement un CV plus faible sans être des IA).
    """
    words     = get_words(text)
    sentences = get_sentences(text)

    if len(words) < 80 or not sentences:
        return {
            'score': 0, 'label': 'Non analysable (texte trop court)',
            'metrics': {}, 'is_academic': False,
        }

    is_academic = _is_academic_text(words)

    # ── M1 : Burstiness (CV longueurs de phrases) ────────────────────────────
    lens     = [len(s.split()) for s in sentences]
    cv_sent  = _cv(lens)
    # Faible CV → IA-like.  Seuil humain typique : CV ≈ 0.45
    # Calibration texte technique : décale le seuil de 0.10 pour réduire les faux positifs
    calibration  = 0.10 if is_academic else 0.0
    burstiness_m = max(0.0, 1.0 - min(cv_sent / 0.45, 1.0) - calibration)

    # ── M2 : Formules IA ─────────────────────────────────────────────────────
    text_lower   = text.lower()
    phrase_count = sum(1 for p in _AI_PHRASES if p in text_lower)
    phrase_m     = min(phrase_count / 8.0, 1.0)

    # ── M3 : Répétition de 4-grammes ─────────────────────────────────────────
    fg_list = [tuple(words[i:i+4]) for i in range(len(words) - 3)]
    if fg_list:
        fg_counts   = Counter(fg_list)
        n_repeated  = sum(1 for c in fg_counts.values() if c > 1)
        n_unique_fg = len(fg_counts)
        repetition_m = min(n_repeated / max(n_unique_fg * 0.08, 1), 1.0)
    else:
        repetition_m = 0.0

    # ── M4 : Uniformité des paragraphes ──────────────────────────────────────
    paragraphs = [p.strip() for p in text.split('\n\n') if len(p.split()) > 5]
    if len(paragraphs) > 1:
        plens  = [len(p.split()) for p in paragraphs]
        cv_par = _cv(plens)
        para_m = max(0.0, 1.0 - min(cv_par / 0.60, 1.0))
    else:
        para_m = 0.35   # neutre si texte sans paragraphes distincts

    # ── M5 : Richesse du vocabulaire (TTR — normalisé correctement) ───────────
    windows  = [words[i:i+200] for i in range(0, max(1, len(words) - 200), 100)] or [words]
    avg_ttr  = sum(len(set(w)) / max(len(w), 1) for w in windows) / len(windows)
    # Bug v1 corrigé : (avg_ttr - 0.3) / 0.7 pouvait être négatif.
    # Plage réelle : humain 0.40–0.90, IA 0.55–0.75 → pas très discriminant seul.
    ttr_m = max(0.0, min((avg_ttr - 0.30) / 0.55, 1.0))

    # ── M6 : Uniformité de la ponctuation ────────────────────────────────────
    # Densité de ponctuation (virgules, tirets, deux-points) par phrase
    punc_densities = []
    for s in sentences:
        n_words = len(s.split())
        if n_words >= 5:
            n_punc = len(re.findall(r'[,;:\-—]', s))
            punc_densities.append(n_punc / n_words)
    if len(punc_densities) > 3:
        cv_punc = _cv(punc_densities)
        punc_m  = max(0.0, 1.0 - min(cv_punc / 0.80, 1.0))
    else:
        punc_m = 0.30

    # ── Score final pondéré ──────────────────────────────────────────────────
    score = (
        burstiness_m  * 0.25 +
        phrase_m      * 0.20 +
        repetition_m  * 0.20 +
        para_m        * 0.15 +
        ttr_m         * 0.12 +
        punc_m        * 0.08
    ) * 100
    score = max(0.0, min(100.0, score))

    if score < 25:
        label = 'Probablement humain'
    elif score < 55:
        label = 'Mixte / Assisté par IA'
    else:
        label = 'Probablement généré par IA'

    return {
        'score':       round(score, 1),
        'label':       label,
        'is_academic': is_academic,
        'metrics': {
            'burstiness_phrases_pct':     round(cv_sent * 100, 1),
            'formules_ia_detectees':       phrase_count,
            'repetition_4grammes_pct':     round(repetition_m * 100, 1),
            'uniformite_paragraphes_pct':  round(para_m * 100, 1),
            'richesse_vocabulaire_pct':    round(avg_ttr * 100, 1),
            'uniformite_ponctuation_pct':  round(punc_m * 100, 1),
        },
    }


# ─────────────────────────────────────────────────────────────────────────────
# DÉTECTION DE PLAGIAT — v2
# ─────────────────────────────────────────────────────────────────────────────

def _make_chunks(words: list, size: int = _CHUNK_SIZE, step: int = _CHUNK_STEP) -> list:
    """
    Découpe une liste de mots en chunks chevauchants de `size` mots avec un pas de `step`.
    Retourne une liste de chaînes (reconstitution des mots).
    Si le texte est trop court pour être découpé, retourne un seul chunk.
    """
    if len(words) <= size:
        return [' '.join(words)]
    chunks = []
    for i in range(0, len(words) - size // 2, step):
        chunk = words[i:i + size]
        if len(chunk) >= size // 4:   # ignorer les micro-chunks en fin de texte
            chunks.append(' '.join(chunk))
    return chunks or [' '.join(words)]


def analyse_plagiat(text: str, corpus: list) -> dict:
    """
    Compare `text` contre `corpus` (liste de tuples (id, titre, texte)).

    Méthodes combinées (sklearn disponible) :
      A (35%) TF-IDF cosinus document complet, mots-contenu, n-grammes 1-3
              → détecte le plagiat massif.
      B (45%) TF-IDF cosinus sur chunks 500-mots (fenêtre glissante, pas 250)
              → détecte le plagiat localisé (un seul chapitre copié).
      C (20%) TF-IDF cosinus sur n-grammes de caractères 3-5
              → robuste aux variantes orthographiques, conjugaisons, synonymes proches.

    Fallback sans sklearn :
      Jaccard sur 3-grammes et 5-grammes de mots-contenu, avec comparaison par chunks.

    Le score final par paire = max(pondération A+B+C) → reflète la similarité maximale.
    """
    words_raw   = get_words(text)
    words_clean = get_words_content(text)

    if len(words_raw) < 30:
        return {'score': 0, 'label': 'Document trop court', 'matches': []}
    if not corpus:
        return {'score': 0, 'label': 'Aucun document de référence disponible', 'matches': []}

    matches = []

    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity
        import numpy as np

        corpus_ids    = [c[0] for c in corpus]
        corpus_titres = [c[1] for c in corpus]
        corpus_texts  = [c[2] for c in corpus]

        # Versions sans mots vides pour les méthodes A et B
        corpus_clean = [' '.join(get_words_content(t)) for t in corpus_texts]
        text_clean   = ' '.join(words_clean)

        # ── A) TF-IDF document complet (mots) ────────────────────────────────
        vect_word = TfidfVectorizer(
            ngram_range=(1, 3), sublinear_tf=True, min_df=1, analyzer='word',
        )
        tfidf_word = vect_word.fit_transform([text_clean] + corpus_clean)
        sims_a     = cosine_similarity(tfidf_word[0:1], tfidf_word[1:])[0] * 100

        # ── B) TF-IDF par chunks 500-mots ────────────────────────────────────
        chunks = _make_chunks(words_clean)
        if len(chunks) > 1:
            chunks_vec = vect_word.transform(chunks)
            # Score max parmi tous les chunks pour chaque document de référence
            sims_b = cosine_similarity(chunks_vec, tfidf_word[1:]).max(axis=0) * 100
        else:
            sims_b = sims_a.copy()

        # ── C) N-grammes de caractères (paraphrase légère) ────────────────────
        vect_char = TfidfVectorizer(
            ngram_range=(3, 5), sublinear_tf=True, min_df=1, analyzer='char_wb',
        )
        try:
            tfidf_char = vect_char.fit_transform([text] + corpus_texts)
            sims_c     = cosine_similarity(tfidf_char[0:1], tfidf_char[1:])[0] * 100
        except Exception:
            sims_c = np.zeros(len(corpus))

        # Score combiné pondéré par document
        sims_final = sims_a * 0.35 + sims_b * 0.45 + sims_c * 0.20

        for i, (doc_id, titre) in enumerate(zip(corpus_ids, corpus_titres)):
            sim = float(sims_final[i])
            if sim > _MATCH_THRESH:
                matches.append({
                    'doc_id':     doc_id,
                    'titre':      titre,
                    'similarite': round(sim, 1),
                })

    except ImportError:
        # ── Fallback Jaccard enrichi (sans sklearn) ───────────────────────────
        target3 = get_ngrams(words_clean, 3)
        target5 = get_ngrams(words_clean, 5)

        # Chunks pour la comparaison localisée
        chunk_word_lists = [
            words_clean[i:i + _CHUNK_SIZE]
            for i in range(0, len(words_clean), _CHUNK_STEP)
            if len(words_clean[i:i + _CHUNK_SIZE]) > 20
        ]

        for doc_id, titre, other_text in corpus:
            other_clean = get_words_content(other_text)
            o3 = get_ngrams(other_clean, 3)
            o5 = get_ngrams(other_clean, 5)

            # Jaccard global
            u3, u5 = len(target3 | o3), len(target5 | o5)
            sim_global = (
                (len(target3 & o3) / u3 if u3 else 0) * 0.4 +
                (len(target5 & o5) / u5 if u5 else 0) * 0.6
            )

            # Jaccard par chunks (détecte plagiat localisé)
            sim_chunk = 0.0
            for chunk_w in chunk_word_lists:
                if len(chunk_w) < 10:
                    continue
                c3 = get_ngrams(chunk_w, 3)
                u  = len(c3 | o3)
                if u:
                    sim_chunk = max(sim_chunk, len(c3 & o3) / u)

            # Combine : le max des deux approches (une détecte global, l'autre local)
            sim_pct = max(sim_global, sim_chunk * 0.85) * 100
            if sim_pct > _MATCH_THRESH:
                matches.append({
                    'doc_id':     doc_id,
                    'titre':      titre,
                    'similarite': round(sim_pct, 1),
                })

    matches.sort(key=lambda x: x['similarite'], reverse=True)
    max_sim = matches[0]['similarite'] if matches else 0.0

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
