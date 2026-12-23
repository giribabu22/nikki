from __future__ import annotations


def U(text, act, beh, intent="chat", norm=None, note="", risk=None, stt=None):
    return {"u": text, "act": act, "beh": beh, "intent": intent, "norm": norm or text,
            "note": note, "risk": risk, "stt": stt}


def N(text):
    return {"n": text}


def C(group, cat, turns, lang="en", style="spoken", src="synthetic", review=None, split=None):
    return {"group": group, "cat": cat, "turns": turns, "lang": lang, "style": style,
            "src": src, "review": review, "split": split}


ACTS = {
    "greeting", "chat", "question", "follow_up", "topic_switch", "correction", "self_correction",
    "confirm_yes", "confirm_no", "uncertain_answer", "action_request", "incomplete",
    "interruption", "acknowledgement", "cancel", "unclear_speech", "negated_request",
    "request_repeat",
}

BEHAVIORS = {
    "respond_chat", "run_action", "ask_confirmation", "ask_clarification", "safe_cancel",
    "answer_pending_question", "acknowledge", "no_action", "repeat_request",
}

CATEGORIES = [
    "everyday", "greetings", "questions_answers", "follow_ups", "context_references",
    "topic_switching", "indian_english", "hinglish", "telugu_english", "nikki_name_variants",
    "app_software_names", "stt_errors", "negation_contradiction", "ambiguous_commands",
    "numbers_dates_times", "yes_no_confirmation", "corrections_self_corrections",
    "incomplete_sentences", "interruptions_recovery", "informal_language",
]
EXTRA_CATEGORIES = ["safety_ambiguity", "simple_command_seed"]

STYLES = {"spoken", "terse", "verbose", "informal", "code_mixed", "asr_error", "typed_like"}
LANGUAGES = {"en", "en-IN", "hi-en", "te-en"}
REVIEW_STATUSES = {
    "verified_existing",
    "human_approved",
    "pending_human_review",
    "pending_native_speaker_review",
    "synthetic_assistant_checked",
    "pending_owner_review",
    "rejected",
}
APPROVED_FOR_TRAINING = {"verified_existing", "human_approved"}
