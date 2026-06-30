import re

TOPIC_STARTERS = re.compile(
    r"^(the |this |it |there |these |those |one |ai |such |each |all |both |many )",
    re.IGNORECASE,
)

CONCLUSION_PHRASES = [
    "in conclusion", "to summarize", "in summary", "to conclude",
    "overall,", "in closing", "to wrap up", "in the end,",
    "all in all", "taken together", "in light of",
]

HEDGING_PHRASES = [
    "it is worth noting", "it is important to note", "it should be noted",
    "one must consider", "we must consider", "one could argue",
    "it can be argued", "as we can see", "as mentioned",
]


def _tokenize_sentences(text: str) -> list[str]:
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    return [s.strip() for s in sentences if len(s.strip()) > 3]


def _topic_sentence_score(sentences: list[str]) -> float:
    """High % of topic-opener sentences = AI-like. Returns 0-1."""
    if not sentences:
        return 0.5
    count = sum(1 for s in sentences if TOPIC_STARTERS.match(s))
    ratio = count / len(sentences)
    # >60% topic-sentence openers is very AI-like
    score = min(1.0, ratio / 0.6)
    return round(score, 4)


def _conclusion_phrase_score(text: str, sentences: list[str]) -> float:
    """Presence of formal conclusion/summary language = AI-like. Returns 0-1."""
    if not sentences:
        return 0.0
    text_lower = text.lower()
    count = sum(1 for phrase in CONCLUSION_PHRASES if phrase in text_lower)
    count += sum(1 for phrase in HEDGING_PHRASES if phrase in text_lower)
    density = count / len(sentences)
    score = min(1.0, density / 0.25)
    return round(score, 4)


def _paragraph_structure_score(text: str) -> float:
    """
    AI text often has consistent paragraph lengths. Measures paragraph-length
    variance — low variance = AI-like.
    """
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    if len(paragraphs) < 2:
        return 0.5
    lengths = [len(p.split()) for p in paragraphs]
    mean = sum(lengths) / len(lengths)
    if mean == 0:
        return 0.5
    import math
    variance = sum((l - mean) ** 2 for l in lengths) / len(lengths)
    cv = math.sqrt(variance) / mean
    score = max(0.0, 1.0 - cv / 1.0)
    return round(score, 4)


def classify_with_discourse(text: str) -> dict:
    """
    Returns dict with discourse_score ∈ [0.0, 1.0].
    1.0 = structured/formulaic (AI-like); 0.0 = natural/varied (human-like).
    """
    sentences = _tokenize_sentences(text)
    topic_score = _topic_sentence_score(sentences)
    conclusion_score = _conclusion_phrase_score(text, sentences)
    structure_score = _paragraph_structure_score(text)

    discourse_score = (
        0.40 * topic_score +
        0.35 * conclusion_score +
        0.25 * structure_score
    )
    discourse_score = round(max(0.0, min(1.0, discourse_score)), 4)

    return {
        "discourse_score": discourse_score,
        "topic_sentence_score": topic_score,
        "conclusion_phrase_score": conclusion_score,
        "paragraph_structure_score": structure_score,
    }
