import os
import uuid
from dotenv import load_dotenv
from flask import Flask, request, jsonify
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

load_dotenv()

from storage import (
    init_db, save_submission, log_event, get_submission,
    update_status, update_verified, save_certificate,
    get_log, get_analytics, new_content_id,
)
from signals.llm_signal import classify_with_llm
from signals.stylo_signal import classify_with_stylometrics
from signals.discourse_signal import classify_with_discourse
from scoring import combine_signals, generate_label

app = Flask(__name__)

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri="memory://",
)

init_db()


@app.route("/submit", methods=["POST"])
@limiter.limit("10 per minute;50 per day")
def submit():
    body = request.get_json(silent=True)
    if not body or not body.get("text") or not body.get("creator_id"):
        return jsonify({"error": "Both 'text' and 'creator_id' fields are required."}), 400

    text = body["text"].strip()
    creator_id = body["creator_id"].strip()
    content_type = body.get("content_type", "text")

    # For image_metadata, use the metadata field if provided
    if content_type == "image_metadata":
        text = body.get("metadata", text).strip()
        if not text:
            return jsonify({"error": "Field 'metadata' is required for image_metadata content type."}), 400

    if len(text) < 10:
        return jsonify({"error": "Text is too short to analyze (minimum 10 characters)."}), 400

    content_id = new_content_id()

    # Signal 1: LLM classification
    llm_score, llm_reasoning = classify_with_llm(text)

    # Signal 2: Stylometric heuristics
    stylo_result = classify_with_stylometrics(text)
    stylo_score = stylo_result["stylo_score"]

    # Signal 3: Discourse structure (ensemble)
    discourse_result = classify_with_discourse(text)
    discourse_score = discourse_result["discourse_score"]

    # Combine signals and generate label
    confidence, attribution = combine_signals(llm_score, stylo_score, discourse_score)
    label = generate_label(attribution, confidence)

    save_submission(
        content_id=content_id,
        creator_id=creator_id,
        text=text,
        attribution=attribution,
        confidence=confidence,
        llm_score=llm_score,
        stylo_score=stylo_score,
        discourse_score=discourse_score,
        label=label,
        content_type=content_type,
    )

    log_event(content_id, "classification", {
        "creator_id": creator_id,
        "attribution": attribution,
        "confidence": confidence,
        "llm_score": llm_score,
        "llm_reasoning": llm_reasoning,
        "stylo_score": stylo_score,
        "sentence_variance_score": stylo_result["sentence_variance_score"],
        "ttr_score": stylo_result["ttr_score"],
        "transition_score": stylo_result["transition_score"],
        "discourse_score": discourse_score,
        "topic_sentence_score": discourse_result["topic_sentence_score"],
        "conclusion_phrase_score": discourse_result["conclusion_phrase_score"],
        "paragraph_structure_score": discourse_result["paragraph_structure_score"],
        "status": "classified",
        "content_type": content_type,
    })

    return jsonify({
        "content_id": content_id,
        "creator_id": creator_id,
        "attribution": attribution,
        "confidence": confidence,
        "llm_score": llm_score,
        "stylo_score": stylo_score,
        "discourse_score": discourse_score,
        "label": label,
        "status": "classified",
        "content_type": content_type,
    }), 200


@app.route("/appeal", methods=["POST"])
def appeal():
    body = request.get_json(silent=True)
    if not body or not body.get("content_id") or not body.get("creator_reasoning"):
        return jsonify({"error": "Both 'content_id' and 'creator_reasoning' fields are required."}), 400

    content_id = body["content_id"].strip()
    reasoning = body["creator_reasoning"].strip()

    submission = get_submission(content_id)
    if not submission:
        return jsonify({"error": f"No submission found with content_id '{content_id}'."}), 404

    if submission["status"] == "under_review":
        return jsonify({
            "status": "already_under_review",
            "content_id": content_id,
            "message": "This content is already under review.",
        }), 200

    update_status(content_id, "under_review")

    log_event(content_id, "appeal", {
        "creator_reasoning": reasoning,
        "original_attribution": submission["attribution"],
        "original_confidence": submission["confidence"],
        "original_llm_score": submission["llm_score"],
        "original_stylo_score": submission["stylo_score"],
        "status": "under_review",
    })

    return jsonify({
        "status": "received",
        "content_id": content_id,
        "message": "Your appeal has been received and this content has been flagged for manual review.",
    }), 200


@app.route("/verify", methods=["POST"])
def verify():
    body = request.get_json(silent=True)
    if not body or not body.get("content_id") or not body.get("attestation"):
        return jsonify({"error": "Both 'content_id' and 'attestation' fields are required."}), 400

    content_id = body["content_id"].strip()
    attestation = body["attestation"].strip()

    submission = get_submission(content_id)
    if not submission:
        return jsonify({"error": f"No submission found with content_id '{content_id}'."}), 404

    cert_id = str(uuid.uuid4())
    save_certificate(cert_id, content_id, submission["creator_id"], attestation)
    update_verified(content_id)

    log_event(content_id, "certificate_issued", {
        "cert_id": cert_id,
        "creator_id": submission["creator_id"],
        "attestation": attestation,
    })

    return jsonify({
        "cert_id": cert_id,
        "content_id": content_id,
        "creator_id": submission["creator_id"],
        "verified_label": "[CREATOR VERIFIED] " + submission["label"],
        "message": "Provenance certificate issued. This creator has attested to authoring this content.",
        "issued_at": __import__("storage").now_iso(),
    }), 200


@app.route("/log", methods=["GET"])
def log():
    entries = get_log(limit=20)
    return jsonify({"entries": entries}), 200


@app.route("/analytics", methods=["GET"])
def analytics():
    stats = get_analytics()
    return jsonify(stats), 200


@app.errorhandler(429)
def rate_limit_exceeded(e):
    return jsonify({
        "error": "Rate limit exceeded. Please wait before submitting again.",
        "retry_after": str(e.description),
    }), 429


if __name__ == "__main__":
    app.run(debug=True)
