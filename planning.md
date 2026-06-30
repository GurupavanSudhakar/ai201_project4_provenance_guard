# Provenance Guard — Planning Document

## Overview

Provenance Guard is a backend API that classifies submitted creative text as AI-generated or human-written, scores confidence, surfaces transparency labels, handles creator appeals, and enforces rate limiting and audit logging.

---

## Detection Signals

### Signal 1: LLM Classification (Groq — llama-3.3-70b-versatile)

**What it measures**: Holistic semantic and stylistic patterns that distinguish LLM-generated text from human writing. The model evaluates writing naturalness, word-choice predictability, structural coherence, and the kinds of phrasing patterns that language models tend to produce (e.g., overly balanced clauses, formulaic hedging, uniform paragraph structure).

**Output**: `llm_score` — a float between 0.0 and 1.0, where 1.0 means "highly likely AI-generated." Returned as a structured JSON response: `{"ai_probability": 0.XX, "reasoning": "..."}`.

**Blind spots**: High-quality AI writing deliberately tuned to mimic a specific human's voice may score lower than it should. Very short texts (<50 words) give the model insufficient signal. Extremely casual AI output ("sure, here ya go!") may score low.

### Signal 2: Stylometric Heuristics (pure Python, no external libraries)

**What it measures**: Statistical properties of the text that differ systematically between human and AI writing:
- **Sentence length variance**: AI-generated text tends to produce sentences of more uniform length. Human writing is more erratic — a long sentence followed by a fragment, or vice versa. Measured as the coefficient of variation (std / mean) of sentence word counts, then inverted so uniformity → high score.
- **Type-token ratio (TTR)**: Vocabulary diversity — unique words divided by total words. AI tends toward slightly lower diversity due to repetition of common phrasings. Short texts inflate TTR artificially, so this is normalized.
- **Formal transition phrase density**: Count of phrases like "Furthermore," "Moreover," "In addition," "It is important to note," "It is worth mentioning" per sentence. AI text over-uses these structural connectives.

**Output**: `stylo_score` — a float 0.0–1.0, where 1.0 means "statistically more AI-like." Computed as a weighted average: `0.40 * uniformity_score + 0.35 * (1 - ttr_normalized) + 0.25 * transition_density_score`.

**Blind spots**: Formal academic writing by humans (PhD theses, legal briefs) scores AI-like due to natural structural uniformity. Deliberately casual AI output that mimics informal registers will score low. Very short texts (<3 sentences) produce unstable variance measurements.

### How outputs are combined

```
confidence = 0.60 * llm_score + 0.40 * stylo_score
```

LLM gets higher weight (0.60) because it captures semantic patterns that heuristics miss. Stylometrics (0.40) provides a structurally independent cross-check that doesn't rely on API calls and catches cases where the LLM signal is uncertain.

---

## Uncertainty Representation

### What does a confidence score of 0.6 mean?

A score of 0.6 means both signals lean toward AI, but neither strongly. The LLM might have returned 0.65 ("probably AI but not certain") and stylometrics 0.52 ("slightly more uniform than typical human writing"). This is not enough evidence to label the content as AI-generated — calling it AI at 0.6 would produce too many false positives on formal human writing. The system instead returns "uncertain" and gives the creator a path to appeal.

### Thresholds

| Range | Attribution | Label Category |
|---|---|---|
| confidence ≥ 0.72 | `likely_ai` | HIGH_CONFIDENCE_AI |
| 0.38 < confidence < 0.72 | `uncertain` | UNCERTAIN |
| confidence ≤ 0.38 | `likely_human` | HIGH_CONFIDENCE_HUMAN |

**Why 0.72 / 0.38 rather than symmetric 0.7 / 0.3?**

The thresholds are intentionally asymmetric, biased toward calling things uncertain rather than AI-generated. A false positive (labeling a human writer's work as AI-generated) is worse than a false negative on a creative platform — it unfairly damages a real creator's reputation. The asymmetry means the system needs stronger evidence to call something AI than to call it human.

A score of 0.51 and 0.71 both produce the UNCERTAIN label, but the numeric confidence shown in the label and API response lets a human reviewer distinguish them. The label text for uncertain content explicitly invites an appeal.

### Calibration validation plan

Test the scoring function on 4 deliberately chosen inputs before integrating:
1. Clearly AI-generated (corporate AI text — should score ≥ 0.75)
2. Clearly human-written (casual informal writing — should score ≤ 0.35)
3. Formal human academic prose (should land in uncertain zone, 0.40–0.65)
4. Lightly-edited AI output (should land mid-range, 0.50–0.70)

If inputs 1 and 2 don't produce scores on opposite ends of the range, investigate which signal is misbehaving by printing both signal scores separately.

---

## Transparency Label Variants

These are the exact strings the system returns in the `label` field of API responses.

| Variant | Condition | Exact label text |
|---|---|---|
| High-confidence AI | confidence ≥ 0.72 | "This post appears to have been generated with AI assistance. Our analysis is fairly confident in this assessment ([CONF]% confidence). If you wrote this yourself, you can dispute this label using the appeal option below." |
| Uncertain | 0.38 < confidence < 0.72 | "We couldn't determine with confidence whether this post was written by a person or created with AI assistance. Our signals gave mixed results. You can request a manual review if you believe this assessment is wrong." |
| High-confidence Human | confidence ≤ 0.38 | "This post appears to have been written by a person. Our analysis found no strong indicators of AI generation ([CONF]% confidence). This reflects our best assessment, not a guarantee." |

`[CONF]` is replaced with the actual confidence percentage (e.g., `84%`) at label generation time.

Design rationale:
- Plain language throughout — no "classifier," "logit," "probability," or technical terms
- The AI label explicitly surfaces the appeal path, because false positives are the worst outcome
- The human label includes "not a guarantee" to set honest expectations
- The uncertain label doesn't take a side — it explains the system's uncertainty directly

---

## Appeals Workflow

**Who can submit an appeal**: Any creator who has a `content_id` from a previous `/submit` call. In production this would be authenticated; in this implementation any caller with a valid `content_id` can appeal.

**What they provide**:
- `content_id` (from the original submission response)
- `creator_reasoning` (free text: why they believe the classification is wrong)

**What the system does**:
1. Looks up the `content_id` in the submissions database. Returns 404 if not found.
2. Updates the submission's `status` from `"classified"` to `"under_review"`.
3. Writes an appeal entry to the audit log with `event_type: "appeal"`, preserving the original classification data (attribution, confidence, signal scores) alongside the `creator_reasoning`.
4. Returns a confirmation: `{"status": "received", "content_id": "...", "message": "Your appeal has been received and this content has been flagged for manual review."}`.

Automated re-classification is not implemented. A human reviewer would open `GET /log` and see all entries with `event_type: "appeal"` alongside the original `event_type: "classification"` entry for the same `content_id`.

**What a human reviewer sees**: The audit log entry for an appeal includes the original verdict, confidence score, both signal scores, and the creator's reasoning — all the context needed to make a manual determination.

---

## Anticipated Edge Cases

**1. Minimalist poem with deliberate repetition and simple vocabulary**

Example: a haiku sequence or a poem using anaphora ("I am the one who waits / I am the one who watches..."). The stylometric signal will flag this as AI-like because of low type-token ratio (few unique words) and high sentence-length uniformity (short, regular lines). The LLM signal may partially compensate if it recognizes poetic structure, but the combined score could land in the uncertain or even likely-AI range for genuinely human-written poetry.

The system's response: the transparent uncertainty label invites appeal, which is the right outcome. The flaw is that the creator bears the burden of appealing for legitimate artistic choices.

**2. Formal academic prose written by a human**

Example: a paragraph from a PhD dissertation. Uniform sentence structure, technical vocabulary used consistently, transition phrases ("This finding suggests...", "Furthermore..."), methodical argument progression — all of these are stylometric markers the system associates with AI. Both signals may score this in the uncertain-to-AI range when the author is clearly human. The LLM signal is the main hope here, as it can recognize disciplinary writing conventions, but it may still assign moderate AI probability to very polished academic prose.

---

## Architecture

```
POST /submit
    │
    ├─── Signal 1: LLM (Groq llama-3.3-70b-versatile)
    │    signals/llm_signal.py :: classify_with_llm(text) -> float
    │    Returns: llm_score ∈ [0.0, 1.0]
    │
    ├─── Signal 2: Stylometric heuristics (pure Python)
    │    signals/stylo_signal.py :: classify_with_stylometrics(text) -> float
    │    Metrics: sentence-length variance, type-token ratio, transition-phrase density
    │    Returns: stylo_score ∈ [0.0, 1.0]
    │
    ├─── Confidence Scorer
    │    scoring.py :: combine_signals(llm_score, stylo_score) -> (confidence, attribution)
    │    confidence = 0.60 * llm_score + 0.40 * stylo_score
    │    attribution: "likely_ai" | "uncertain" | "likely_human"
    │
    ├─── Label Generator
    │    scoring.py :: generate_label(attribution, confidence) -> str
    │    confidence ≥ 0.72  →  "likely_ai"    →  HIGH_CONFIDENCE_AI label
    │    confidence ≤ 0.38  →  "likely_human" →  HIGH_CONFIDENCE_HUMAN label
    │    otherwise          →  "uncertain"    →  UNCERTAIN label
    │
    ├─── Audit Log (SQLite)
    │    storage.py :: log_event(content_id, event_type, data)
    │    Writes: content_id, creator_id, timestamp, attribution, confidence,
    │            llm_score, stylo_score, status="classified", event_type="classification"
    │
    └─── Response JSON:
         { content_id, creator_id, attribution, confidence, llm_score, stylo_score, label, status }

POST /appeal
    │
    ├─── Lookup content_id in submissions table (404 if missing)
    ├─── Update submissions.status → "under_review"
    ├─── log_event(content_id, event_type="appeal", { original classification + creator_reasoning })
    └─── Response: { status: "received", content_id, message }

GET /log
    └─── Returns last 20 audit log entries as JSON array, newest first

GET /analytics   (stretch)
    └─── Returns aggregate stats: total submissions, AI/human/uncertain counts, appeal rate, avg confidence

POST /verify     (stretch)
    └─── Issues a provenance certificate for a content_id
```

**Submission flow narrative**: A piece of text enters via POST /submit along with a creator_id. It flows through two parallel signal functions — the LLM classifier sends it to Groq and gets a semantic AI-probability score; the stylometric analyzer computes sentence-level statistics to get a structural uniformity score. The confidence scorer combines these with a 60/40 weighted average, applies asymmetric thresholds, and determines the attribution label. A transparency label string is generated and the whole result is persisted to the audit log. The response returns the content_id, attribution, confidence, both signal scores, and the human-readable label.

**Appeal flow narrative**: A creator POSTs their content_id and reasoning to /appeal. The system looks up the original submission, updates its status to "under_review," and writes an appeal entry to the audit log that preserves the original classification data alongside the creator's reasoning. No re-classification occurs — the entry sits in the log for a human reviewer.

---

## AI Tool Plan

### M3 — Submission endpoint + Signal 1 (Groq)

**Spec sections provided**: Detection Signals (Signal 1 section) + Architecture diagram

**What I'll ask**: Generate (1) a Flask app skeleton with POST /submit accepting `{text, creator_id}` and returning a stub response, and (2) a `classify_with_llm(text)` function using the Groq Python SDK that sends text to `llama-3.3-70b-versatile` with a system prompt asking for a JSON response `{"ai_probability": float, "reasoning": string}`, parses the response, and returns the float.

**How I'll verify**: Call `classify_with_llm()` directly with the 4 test inputs from the spec before wiring into the endpoint. Check that (a) the function signature returns a float between 0 and 1, (b) the clearly-AI input scores noticeably higher than the clearly-human input, and (c) the Flask route structure matches my API contract (POST /submit returns content_id, attribution, confidence, label).

### M4 — Second signal + confidence scoring

**Spec sections provided**: Detection Signals (Signal 2 section) + Uncertainty Representation + Architecture diagram

**What I'll ask**: Generate (1) a `classify_with_stylometrics(text)` function computing sentence-length variance, type-token ratio, and transition-phrase density, combining them into a 0–1 score with the formula in my spec, and (2) a `combine_signals(llm_score, stylo_score)` function and `generate_label(attribution, confidence)` function implementing the exact thresholds from my planning doc (0.38 / 0.72).

**What I'll check**: After generating, verify the thresholds in the generated scoring function match 0.38 / 0.72 exactly — AI tools sometimes implement "reasonable-looking" thresholds like 0.33 / 0.67 that silently diverge. Run all 4 test inputs through both signals separately to understand where they agree and disagree.

### M5 — Production layer

**Spec sections provided**: Transparency Label Variants + Appeals Workflow + Architecture diagram

**What I'll ask**: Generate (1) the exact `generate_label()` function using the verbatim label text strings from my planning doc (not invented variations), and (2) the POST /appeal endpoint that updates status to "under_review" and writes an appeal entry to the audit log.

**How I'll verify**: Test that all three label variants are reachable by submitting text that produces high-AI, high-human, and borderline scores. Verify the appeal endpoint updates status (GET /log should show "under_review" on the submission entry and a separate appeal entry with creator_reasoning populated).

---

## Stretch Feature Plans

### Ensemble Detection (Signal 3: Discourse Structure)

Add `signals/discourse_signal.py` computing: (1) percentage of sentences starting with topic-sentence pronouns ("The/This/It/There"), (2) formal conclusion/summary phrase frequency ("In conclusion," "To summarize," "Overall,"), (3) paragraph-initial sentence length vs. mean sentence length (AI paragraphs often start with longer, more structured sentences).

Updated scoring formula: `0.50 * llm_score + 0.30 * stylo_score + 0.20 * discourse_score`

Conflict resolution: When signals split (e.g., LLM says human, stylometrics say AI), the LLM score acts as a tiebreaker. If LLM confidence is low (score 0.40–0.60), the UNCERTAIN label fires regardless of what the other signals say. The API response will expose all three signal scores alongside the ensemble result.

### Analytics Dashboard

GET /analytics endpoint querying the audit log to return:
- `total_submissions`: count of classification events
- `ai_count` / `human_count` / `uncertain_count`: verdict distribution
- `total_appeals`: count of appeal events
- `appeal_rate`: appeals / total_submissions
- `avg_confidence`: mean confidence across all classified submissions

### Provenance Certificate

POST /verify: creator provides `{content_id, attestation}` where attestation is a plain-text statement ("I attest that I authored this content"). System stores a `certificates` record (cert_id, content_id, creator_id, attestation, issued_at) and marks the content with `verified: true`. Subsequent calls return a modified label prefixed with "[CREATOR VERIFIED] " to distinguish it from the standard transparency label. This is a self-attestation model (no cryptographic proof), appropriate for a prototype — the value is in logging the attestation, not in technical verification.

### Multi-Modal Support

Extend POST /submit to accept `content_type: "image_metadata"` with a `metadata` field containing image alt text, caption, or EXIF description text. The same LLM and stylometric signals run on the metadata string. A `content_type` field is added to the audit log entry. The LLM prompt is adjusted slightly to note it's evaluating metadata rather than prose. Key limitation: image metadata is typically very short (10–30 words), making both signals unreliable — this is documented in README.
