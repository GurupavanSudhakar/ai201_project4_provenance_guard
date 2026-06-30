import re
import math

TRANSITION_PHRASES = [
    "furthermore", "moreover", "in addition", "additionally",
    "it is important to note", "it is worth mentioning", "it should be noted",
    "in conclusion", "to summarize", "in summary", "to conclude",
    "on the other hand", "in contrast", "nevertheless", "however",
    "as a result", "therefore", "consequently", "thus", "hence",
    "first and foremost", "last but not least",
]


def _tokenize_sentences(text: str) -> list[str]:
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    return [s.strip() for s in sentences if len(s.strip()) > 3]


def _sentence_length_variance_score(sentences: list[str]) -> float:
    """High score = uniform (AI-like), low score = variable (human-like)."""
    if len(sentences) < 3:
        return 0.5
    lengths = [len(s.split()) for s in sentences]
    mean = sum(lengths) / len(lengths)
    if mean == 0:
        return 0.5
    variance = sum((l - mean) ** 2 for l in lengths) / len(lengths)
    std = math.sqrt(variance)
    cv = std / mean
    # Low coefficient of variation = uniform = AI-like. Map to 0-1: CV of 0 → 1.0, CV of 1.5+ → 0.0
    score = max(0.0, 1.0 - cv / 1.5)
    return round(score, 4)


def _type_token_ratio_score(text: str) -> float:
    """Low TTR = less vocabulary diversity = more AI-like. Returns 0-1 where 1 = AI-like."""
    words = re.findall(r"\b[a-z]+\b", text.lower())
    if len(words) < 10:
        return 0.5
    ttr = len(set(words)) / len(words)
    # Normalize: TTR of 0.9+ (very diverse) = score 0.0, TTR of 0.4 or below = score 1.0
    # Human casual text: ~0.7–0.9 TTR. AI text: ~0.55–0.70 TTR.
    score = max(0.0, min(1.0, (0.75 - ttr) / 0.35))
    return round(score, 4)


def _transition_density_score(text: str, sentences: list[str]) -> float:
    """High density of formal transitions = AI-like. Returns 0-1."""
    if not sentences:
        return 0.0
    text_lower = text.lower()
    count = sum(1 for phrase in TRANSITION_PHRASES if phrase in text_lower)
    density = count / len(sentences)
    # 0.3+ transitions per sentence is very AI-like → score 1.0; 0 → score 0.0
    score = min(1.0, density / 0.3)
    return round(score, 4)


def classify_with_stylometrics(text: str) -> dict:
    """
    Returns dict with individual metric scores and combined stylo_score.
    stylo_score: 0.0 = human-like, 1.0 = AI-like.
    """
    sentences = _tokenize_sentences(text)
    variance_score = _sentence_length_variance_score(sentences)
    ttr_score = _type_token_ratio_score(text)
    transition_score = _transition_density_score(text, sentences)

    # Weighted combination
    stylo_score = (
        0.40 * variance_score +
        0.35 * ttr_score +
        0.25 * transition_score
    )
    stylo_score = round(max(0.0, min(1.0, stylo_score)), 4)

    return {
        "stylo_score": stylo_score,
        "sentence_variance_score": variance_score,
        "ttr_score": ttr_score,
        "transition_score": transition_score,
    }
