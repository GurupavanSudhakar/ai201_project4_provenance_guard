# Provenance Guard

A backend API that classifies submitted creative text as AI-generated or human-written, scores confidence, surfaces transparency labels, handles creator appeals, and enforces rate limiting and audit logging.

Built for AI201 Project 4 (Provenance Guard) using Flask + Groq (llama-3.3-70b-versatile) + pure-Python stylometric heuristics + SQLite.

---

## Setup

```bash
python -m venv .venv
# Windows (Git Bash):
source .venv/Scripts/activate
# Windows (Command Prompt):
# .venv\Scripts\activate

pip install -r requirements.txt

# Create .env with your Groq API key:
# GROQ_API_KEY=your_key_here

python app.py
```

---

## API Endpoints

| Method | Path | Description |
|---|---|---|
| POST | `/submit` | Submit text for attribution analysis |
| POST | `/appeal` | Contest a classification decision |
| POST | `/verify` | Issue a provenance certificate (stretch) |
| GET | `/log` | View the last 20 audit log entries |
| GET | `/analytics` | View aggregate detection statistics (stretch) |

---

## Architecture Overview

A submitted piece of text enters via `POST /submit` with a `creator_id`. It flows through three signal functions in sequence: (1) the LLM classifier sends it to Groq and returns a semantic AI-probability score; (2) the stylometric analyzer computes sentence-level statistical properties to get a structural uniformity score; (3) the discourse analyzer measures topic-sentence patterns and formal conclusion language density. The confidence scorer combines these with a weighted average, applies asymmetric thresholds (see below), determines the attribution category, and generates a human-readable transparency label. The full result is persisted to SQLite and written to the audit log. The API response includes the `content_id`, all three signal scores, the combined confidence, the attribution verdict, and the label text.

For appeals: a creator POSTs their `content_id` and reasoning. The system updates the submission's status to `"under_review"` and writes an appeal audit entry that preserves the original classification data alongside the creator's reasoning. No automated re-classification occurs.

```
POST /submit
    ├── Signal 1: LLM (Groq)         → llm_score [0.0–1.0]
    ├── Signal 2: Stylometrics        → stylo_score [0.0–1.0]
    ├── Signal 3: Discourse structure → discourse_score [0.0–1.0]  (ensemble)
    ├── Confidence scorer             → confidence = 0.50*llm + 0.30*stylo + 0.20*discourse
    ├── Label generator               → transparency label text
    ├── SQLite audit log              → structured entry
    └── Response JSON

POST /appeal
    ├── Lookup content_id → 404 if missing
    ├── Update status → "under_review"
    ├── Audit log entry (event_type="appeal")
    └── Response JSON
```

---

## Detection Signals

### Signal 1: LLM Classification (Groq — llama-3.3-70b-versatile)

**What it measures**: Holistic semantic and stylistic patterns. The model evaluates writing naturalness, word-choice predictability, structural coherence, and formulaic phrasing patterns that LLMs tend to produce (balanced clauses, hedging language, impersonal tone).

**Output**: `llm_score` — float 0.0–1.0. The model is prompted to return `{"ai_probability": float, "reasoning": string}`. Score 1.0 = clearly AI-generated.

**What it misses**: High-quality AI writing tuned to mimic a specific human voice. Very short texts (<50 words) where there's insufficient signal to discriminate. Extremely casual AI output that deliberately mimics informal register.

### Signal 2: Stylometric Heuristics (pure Python, no external libraries)

**What it measures**: Statistical text properties that differ between human and AI writing:
- **Sentence length variance** (weight 0.40): AI text has more uniform sentence lengths. Measured as coefficient of variation (std/mean) of sentence word counts — low CV = uniform = AI-like.
- **Type-token ratio** (weight 0.35): Vocabulary diversity. Lower TTR = less diverse = more AI-like.
- **Formal transition phrase density** (weight 0.25): Count of phrases like "Furthermore," "Moreover," "It is important to note" per sentence. AI overuses these structural connectives.

**Output**: `stylo_score` — float 0.0–1.0. 1.0 = statistically AI-like uniformity.

**What it misses**: Formal academic human prose scores AI-like due to natural structural regularity. Deliberately casual AI output scores human-like by mimicking informal registers.

### Signal 3: Discourse Structure Heuristic (ensemble stretch signal)

**What it measures**: Paragraph- and document-level structural patterns typical of LLM outputs:
- **Topic-sentence opener ratio** (weight 0.40): % of sentences starting with "The/This/It/There/These" — LLMs default to topic-sentence construction.
- **Conclusion/hedging phrase density** (weight 0.35): Count of "In conclusion," "To summarize," "It is worth noting" per sentence.
- **Paragraph length uniformity** (weight 0.25): Low paragraph-length variance = AI-like consistent structure.

**Output**: `discourse_score` — float 0.0–1.0.

**What it misses**: Structured human writing (blog posts, essays) that deliberately uses clear topic sentences.

### How signals are combined (ensemble)

```
confidence = 0.50 * llm_score + 0.30 * stylo_score + 0.20 * discourse_score
```

The LLM signal gets the highest weight (0.50) because it captures semantic patterns that heuristics miss. Stylometrics (0.30) provides a structurally independent cross-check. Discourse (0.20) adds document-level structure signal. All three signals are genuinely independent — one is semantic, one is statistical, one is structural — making the combination more informative than any single signal.

**Conflict resolution**: When signals split, the LLM score acts as a tiebreaker. Because the LLM gets the majority weight, a strongly-human LLM score (0.15) combined with mildly-AI stylometrics (0.60) still produces a low combined confidence (~0.32), correctly landing in the human zone.

---

## Confidence Scoring

### Thresholds

| Confidence Range | Attribution | Label Category |
|---|---|---|
| ≥ 0.72 | `likely_ai` | HIGH_CONFIDENCE_AI |
| 0.38–0.72 | `uncertain` | UNCERTAIN |
| ≤ 0.38 | `likely_human` | HIGH_CONFIDENCE_HUMAN |

The thresholds are **intentionally asymmetric** — biased toward calling uncertain content "uncertain" rather than "AI-generated." Labeling a human writer's work as AI-generated is the worse error on a creative platform, so the system requires stronger evidence to call something AI (0.72) than to call it human (0.38). A score of 0.60 produces the same UNCERTAIN label as 0.51, but the numeric confidence shown in the API response and label text lets a human reviewer distinguish them.

### Example submissions with different confidence scores

**High-confidence AI** (clearly AI-generated paragraph):
```json
{
  "text": "Artificial intelligence represents a transformative paradigm shift...",
  "attribution": "likely_ai",
  "confidence": 0.7291,
  "llm_score": 0.85,
  "stylo_score": 0.5488,
  "discourse_score": 0.6972,
  "label": "This post appears to have been generated with AI assistance. Our analysis is fairly confident in this assessment (73% confidence). If you wrote this yourself, you can dispute this label using the appeal option below."
}
```

**High-confidence Human** (casual personal writing):
```json
{
  "text": "ok so i finally tried that new ramen place downtown and honestly?...",
  "attribution": "likely_human",
  "confidence": 0.2278,
  "llm_score": 0.21,
  "stylo_score": 0.237,
  "discourse_score": 0.2583,
  "label": "This post appears to have been written by a person. Our analysis found no strong indicators of AI generation (23% confidence). This reflects our best assessment, not a guarantee."
}
```

Score gap between clearly AI and clearly human: **0.73 vs 0.23** — a 0.50 spread demonstrating meaningful variation.

**Validation approach**: Tested 4 inputs spanning the confidence range (clearly AI, clearly human, formal academic prose, lightly-edited AI output). Formal academic prose correctly landed in the uncertain zone (0.58), demonstrating the system acknowledges genuine ambiguity rather than forcing a binary call.

---

## Transparency Label

All three label variants, written out verbatim:

| Variant | Condition | Exact label text |
|---|---|---|
| **High-confidence AI** | confidence ≥ 0.72 | "This post appears to have been generated with AI assistance. Our analysis is fairly confident in this assessment ([CONF]% confidence). If you wrote this yourself, you can dispute this label using the appeal option below." |
| **Uncertain** | 0.38 < confidence < 0.72 | "We couldn't determine with confidence whether this post was written by a person or created with AI assistance. Our signals gave mixed results. You can request a manual review if you believe this assessment is wrong." |
| **High-confidence Human** | confidence ≤ 0.38 | "This post appears to have been written by a person. Our analysis found no strong indicators of AI generation ([CONF]% confidence). This reflects our best assessment, not a guarantee." |

`[CONF]` is replaced with the actual percentage at label generation time (e.g., "73%").

**Design rationale**: Plain language throughout — no "classifier," "logit," "probability," or other technical terms. The AI label explicitly surfaces the appeal path because false positives are the worst outcome. The human label includes "not a guarantee" to set honest expectations. The uncertain label doesn't take a side — it explains the system's uncertainty and invites appeal. All three variants differ in text, not just in the embedded number.

---

## Rate Limiting

**Configured limits**: `10 per minute` and `50 per day` per IP address, applied to `POST /submit` only.

**Reasoning**: A legitimate creator submits 1–2 pieces per session on a writing platform; 50/day is generous headroom. The 10/minute cap blocks adversarial flooding (a script submitting 100s of texts to probe the classifier) while never frustrating a real user who resubmits after a quick edit. The per-minute window catches burst attacks; the per-day window catches sustained crawlers running overnight.

The `/appeal` and `/log` endpoints are not rate-limited — legitimate users need repeated access to these, and they don't consume expensive API calls.

**Rate limit in action** (12 rapid requests against a 10/minute limit):

```
200
200
200
200
200
200
200
200
200
200
429
429
```

The 11th and 12th requests returned HTTP 429 with the response body:
```json
{
  "error": "Rate limit exceeded. Please wait before submitting again.",
  "retry_after": "10 per 1 minute"
}
```

---

## Audit Log

Every attribution decision and appeal is captured as a structured JSON entry in SQLite, accessible via `GET /log`.

**`GET /log` output** (5 entries from live testing, newest first):

```json
{
  "entries": [
    {
      "id": 5,
      "content_id": "efb3bc4c-4249-4db1-9d34-0974e470518a",
      "event_type": "appeal",
      "timestamp": "2026-06-30T17:54:34.535Z",
      "data": {
        "creator_reasoning": "I wrote this myself for a class on AI ethics. The formal tone is because it was a structured essay assignment, not AI generation.",
        "original_attribution": "likely_ai",
        "original_confidence": 0.7291,
        "original_llm_score": 0.85,
        "original_stylo_score": 0.5488,
        "status": "under_review"
      }
    },
    {
      "id": 4,
      "content_id": "71076541-7e69-4c4d-ad67-b5990253fb70",
      "event_type": "classification",
      "timestamp": "2026-06-30T17:53:51.730Z",
      "data": {
        "attribution": "likely_human",
        "confidence": 0.3089,
        "llm_score": 0.3,
        "stylo_score": 0.2981,
        "discourse_score": 0.3472,
        "status": "classified"
      }
    },
    {
      "id": 3,
      "content_id": "e2ad0ff0-a117-4998-bd6d-7ff2cc62d3e9",
      "event_type": "classification",
      "timestamp": "2026-06-30T17:53:39.788Z",
      "data": {
        "attribution": "uncertain",
        "confidence": 0.5767,
        "llm_score": 0.85,
        "stylo_score": 0.2,
        "discourse_score": 0.4583,
        "status": "classified"
      }
    },
    {
      "id": 2,
      "content_id": "95d13d93-bf7f-4b0b-ae1f-58642dd39d3d",
      "event_type": "classification",
      "timestamp": "2026-06-30T17:53:28.281Z",
      "data": {
        "attribution": "likely_human",
        "confidence": 0.2278,
        "llm_score": 0.21,
        "stylo_score": 0.237,
        "discourse_score": 0.2583,
        "status": "classified"
      }
    },
    {
      "id": 1,
      "content_id": "efb3bc4c-4249-4db1-9d34-0974e470518a",
      "event_type": "classification",
      "timestamp": "2026-06-30T17:53:16.197Z",
      "data": {
        "attribution": "likely_ai",
        "confidence": 0.7291,
        "llm_score": 0.85,
        "stylo_score": 0.5488,
        "discourse_score": 0.6972,
        "status": "classified"
      }
    }
  ]
}
```

Entry 5 shows the appeal alongside the original classification entry (entry 1) for the same `content_id`. Entry 5's `data.status` = `"under_review"` confirms the status update was logged.

---

## Appeals Workflow

**How to submit an appeal**:
```bash
curl -s -X POST http://localhost:5000/appeal \
  -H "Content-Type: application/json" \
  -d '{"content_id": "CONTENT-ID-FROM-SUBMIT", "creator_reasoning": "I wrote this myself..."}'
```

**Sample appeal response**:
```json
{
  "status": "received",
  "content_id": "efb3bc4c-4249-4db1-9d34-0974e470518a",
  "message": "Your appeal has been received and this content has been flagged for manual review."
}
```

After this call, the submission's status in the database changes from `"classified"` to `"under_review"`, and an appeal entry is written to the audit log preserving the original classification data alongside the creator's reasoning. A human reviewer opens `GET /log` and filters for `event_type: "appeal"` entries.

---

## Stretch Features

### Ensemble Detection (3 signals)

Implemented in `signals/discourse_signal.py`. The discourse signal measures document-level structural patterns: topic-sentence opener ratio, formal conclusion/hedging phrase density, and paragraph length uniformity. The three-signal weighting is `0.50*llm + 0.30*stylo + 0.20*discourse`. When signals conflict, the LLM score acts as a tiebreaker due to its higher weight. All three individual scores are exposed in every API response.

### Analytics Dashboard

`GET /analytics` returns aggregate statistics computed from the audit log:

```json
{
  "ai_count": 1,
  "appeal_rate": 0.071,
  "avg_confidence": 0.535,
  "human_count": 2,
  "total_appeals": 1,
  "total_submissions": 14,
  "uncertain_count": 11
}
```

Metrics: detection pattern (AI/human/uncertain counts), appeal rate, and average confidence.

### Provenance Certificate

`POST /verify` accepts `{content_id, attestation}` and issues a certificate:

```json
{
  "cert_id": "ec6d76b1-a5c7-445c-8f2d-3b183554a9f1",
  "content_id": "95d13d93-bf7f-4b0b-ae1f-58642dd39d3d",
  "creator_id": "test-human-1",
  "issued_at": "2026-06-30T17:55:24.896Z",
  "message": "Provenance certificate issued. This creator has attested to authoring this content.",
  "verified_label": "[CREATOR VERIFIED] This post appears to have been written by a person. Our analysis found no strong indicators of AI generation (23% confidence). This reflects our best assessment, not a guarantee."
}
```

The `verified_label` prefixes the standard transparency label with `[CREATOR VERIFIED]` — visually distinct from the unverified label. The certificate is stored in SQLite with the attestation text, `cert_id`, and `issued_at` timestamp. This is a self-attestation model appropriate for a prototype — the value is in logging the creator's explicit claim, not cryptographic proof.

### Multi-Modal Support

`POST /submit` accepts `content_type: "image_metadata"` with a `metadata` field. The same three-signal pipeline runs on the metadata text. Tested directly with image alt-text/caption content:

```
Input: "A serene landscape photograph featuring mountains reflected in a still lake at golden hour. The image captures the natural beauty of the alpine environment with warm tones and perfect symmetry."
llm_score=0.85, stylo_score=0.20, discourse_score=0.46
confidence=0.58, attribution=uncertain
```

The image description scored "uncertain" — appropriately, since professional image descriptions are often polished and AI-like in structure. **Known limitation**: image metadata is typically very short (10–30 words), making both the stylometric and discourse signals unreliable due to insufficient text. The LLM signal dominates for very short metadata.

---

## Known Limitations

**Formal academic prose**: A PhD thesis paragraph, legal brief, or scholarly essay written by a human exhibits the same stylometric markers as AI text — uniform sentence structure, technical vocabulary, structured transitions. The stylometric signal will consistently score these as AI-like. The LLM signal may compensate by recognizing disciplinary writing conventions, but it often assigns high AI-probability to polished academic prose regardless of authorship. The system will typically return "uncertain" for this content type, which is the honest outcome — but it means legitimate academic writers face disproportionate uncertainty labels.

This is a property of the signals: stylometrics penalizes any form of structural regularity, and the LLM was trained to detect AI patterns that overlap significantly with formal writing conventions. Fixing it would require a domain-aware signal that distinguishes "uniform because academic register" from "uniform because language model."

**Minimalist poetry with deliberate repetition**: A poem using anaphora ("I am the one who..." repeated across stanzas) or haiku sequences with short, regular lines will score high on the stylometric signal due to low type-token ratio and uniform sentence length. This is a documented edge case in `planning.md`.

---

## Spec Reflection

**One way the spec helped**: The spec's insistence on writing the three label variants verbatim in `planning.md` before writing any code forced a concrete UX decision early. Having the exact strings locked in meant the implementation of `generate_label()` was a simple lookup — no design decisions left for the code. The spec also pushed asymmetric thresholds (favoring human) before implementation; without that guidance, I would have defaulted to symmetric 0.5 thresholds and produced more false positives.

**One way implementation diverged**: The spec described combining two signals (LLM + stylometrics). During Milestone 4, when testing the four sample inputs, I noticed the LLM gave the formal academic excerpt a high AI score (0.85) while stylometrics gave it a low score (0.20) — and the combined result (0.57) correctly landed in uncertain. Adding the discourse signal as a third input (ensemble stretch) happened during implementation rather than in the original spec because testing revealed that the two-signal system's weak point was exactly the case where LLM and stylometrics diverge. The weighting formula changed from `0.60*llm + 0.40*stylo` to `0.50*llm + 0.30*stylo + 0.20*discourse` as a result.

---

## AI Usage

**Instance 1: Generating the stylometric signal function**

I provided the planning.md Detection Signals section (Signal 2 description) and the architecture diagram and asked Claude to generate `classify_with_stylometrics(text)` computing sentence length variance, type-token ratio, and transition phrase density. The generated function used `statistics.stdev()` from the standard library for variance, which would throw on lists with fewer than 2 items. I revised it to compute variance manually with `sum((l - mean) ** 2 for l in lengths) / len(lengths)`, which handles edge cases. I also overrode the generated weighting — the model initially used equal weights (0.33/0.33/0.33); I changed it to 0.40/0.35/0.25 to give higher weight to sentence-length variance, which I judged the more reliable signal for short texts.

**Instance 2: Generating the Flask app skeleton and rate limiter setup**

I asked Claude to generate a Flask app skeleton with `POST /submit`, `POST /appeal`, and `GET /log` routes, plus Flask-Limiter setup using `storage_uri="memory://"`. The generated code used `flask_limiter >= 3.x` syntax correctly but placed the `@limiter.limit()` decorator as a default on the app rather than on the specific route. I moved it to a per-route decorator on `/submit` only, since `/appeal` and `/log` should not be rate-limited — legitimate users need repeated appeal and log access, and these endpoints don't call the Groq API. I also revised the error handler to return JSON rather than the generated HTML error page, since this is a pure API backend.
