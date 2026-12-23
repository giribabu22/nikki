# Opt-In STT Intake (Privacy-Approved Real Audio Only)

Use this directory to stage **future, explicitly opted-in, privacy-approved** real microphone STT examples before merging them into a future dataset version (`v3+`).

**Do not place unconsented recordings, private user logs from `data/`, or fabricated transcripts/n-best lists here.**

## Schema (`template.jsonl`)

Each line must keep the **original STT output** and the **verified human-corrected transcript** strictly separate:

- `id`: temporary intake id (e.g., `stt-intake-0001`)
- `opt_in_confirmed`: must be `true` (explicit speaker consent recorded)
- `privacy_scrubbed`: must be `true` (names, emails, URLs, phones, project names removed)
- `provider`: e.g., `google`, `faster-whisper`
- `locale`: e.g., `en-IN`, `hi-IN`, `te-IN`
- `confidence`: numeric confidence from provider, or `null` if provider does not return one (e.g., Google Web Speech)
- `original_transcript`: exact top transcript returned by STT (never edited)
- `alternatives`: exact n-best alternatives returned by STT (empty list `[]` if none or not logged; never invented)
- `correct_transcript`: verbatim human-verified spoken text, or `null` if not yet verified
- `alternatives_change_action`: `"yes"`, `"no"`, or `"unknown"`
- `clarification_required`: boolean
- `speaker_language`: `"en"`, `"en-IN"`, `"hi-en"`, or `"te-en"`
- `review_status`: `"pending_human_review"` (or `"pending_native_speaker_review"` for `hi-en`/`te-en`)
- `provenance`: `"live_mic_opt_in"`

## Rules

1. Never backfill `alternatives` from imagination.
2. Never treat `original_transcript` as `correct_transcript` without human verification.
3. Never commit raw audio or PII to git.
