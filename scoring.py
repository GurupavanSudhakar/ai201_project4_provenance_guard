def combine_signals(llm_score: float, stylo_score: float,
                    discourse_score: float = None) -> tuple[float, str]:
    """
    Returns (confidence, attribution).

    Without discourse signal: confidence = 0.60 * llm + 0.40 * stylo
    With discourse signal:    confidence = 0.50 * llm + 0.30 * stylo + 0.20 * discourse

    Thresholds (skewed toward human to minimize false positives):
        confidence >= 0.72  →  "likely_ai"
        confidence <= 0.38  →  "likely_human"
        otherwise           →  "uncertain"
    """
    if discourse_score is not None:
        confidence = 0.50 * llm_score + 0.30 * stylo_score + 0.20 * discourse_score
    else:
        confidence = 0.60 * llm_score + 0.40 * stylo_score

    confidence = round(max(0.0, min(1.0, confidence)), 4)

    if confidence >= 0.72:
        attribution = "likely_ai"
    elif confidence <= 0.38:
        attribution = "likely_human"
    else:
        attribution = "uncertain"

    return confidence, attribution


def generate_label(attribution: str, confidence: float) -> str:
    """
    Returns the exact transparency label text shown to end users.
    Plain language — no technical jargon.
    """
    conf_pct = f"{round(confidence * 100)}%"

    if attribution == "likely_ai":
        return (
            f"This post appears to have been generated with AI assistance. "
            f"Our analysis is fairly confident in this assessment ({conf_pct} confidence). "
            f"If you wrote this yourself, you can dispute this label using the appeal option below."
        )
    elif attribution == "likely_human":
        return (
            f"This post appears to have been written by a person. "
            f"Our analysis found no strong indicators of AI generation ({conf_pct} confidence). "
            f"This reflects our best assessment, not a guarantee."
        )
    else:
        return (
            "We couldn't determine with confidence whether this post was written by a person "
            "or created with AI assistance. Our signals gave mixed results. "
            "You can request a manual review if you believe this assessment is wrong."
        )
