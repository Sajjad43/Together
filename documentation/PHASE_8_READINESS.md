# Phase 8 readiness

| Scope | Verdict | What is currently possible / missing |
|---|---|---|
| A. Standalone LLM development | READY WITH LIMITATIONS | Design and test a provider abstraction using synthetic or approved public transcripts. No actual LLM integration, institutional endpoint selection or real-data approval was assessed. |
| B. Backend integration | NOT READY | The normal route discards processing results, ordinary session operations lack consistent owner checks, actual recent multi-stage HTTP experiment failed memory guard, and LLM schema/failure/privacy policy is unspecified. |
| C. Argon experiments | NOT READY | Linux environments/model assets, cluster policies, scheduler execution, resource limits, paths and GPU implementation are unverified. A portable CPU baseline should precede GPU. |
| D. Real participant deployment | NOT READY | No real microphone acceptance test, representative independent matching evaluation, complete authorization/security/consent/retention review, or deployment operations are established. |

## Where integration belongs

`backend/services/conversation_processing.py:process_round` creates `ConversationProcessingResult`, including `annotated_transcript` and `llm_ready_transcript` from `backend/services/transcript_alignment.py:llm_ready`. In `backend/routes/conversation.py:reflect_on_conversation`, `round_result = await process_round(...)` is inside the request-scoped temporary-audio context. For normal sessions, this value is currently discarded; the public test branch exposes sanitized diagnostics only. `backend/services/session_service.py:SCRIPTED_PROMPTS` and `_response_for` provide the current cyclic scripted next prompt. Future integration can consume only the current round result after processing succeeds and before the round is committed; exact transactional ordering, retries and concurrent cancellation must be specified before implementation. The application does not currently send transcripts to an LLM.

The transcript is round-scoped and formatting uses registration-order session aliases. Unknown labels are generated per invocation and must not be interpreted as cross-round identities. Aliases do not remove identifying content from speech. If diarization fails with fallback enabled, output may be aggregate unknown text; in public D configuration failure aborts processing. If voice matching fails, anonymous attribution can still be produced; the future consumer must see explicit status and decide whether to proceed.

## Proposed contract to design, not existing implementation

- **Request:** versioned schema with current round ID, pseudonymous current-round utterances or text, current question, attribution/diarization quality and a strict instruction policy; avoid raw audio, voice vectors, real names and unnecessary session history. Decide whether contextual data is essential and approved.
- **Response:** schema-validated bounded next question and optionally a non-sensitive outcome/reason code; do not return uncontrolled internal details. Specify language, content limits and user-facing safety behavior. No actual API contract currently exists.
- **Configuration:** define names for approved institutional endpoint/model, timeout, credential source, feature gate and allowed data class only after provider design. Do not embed credentials in Vite, URLs, source or logs. Existing STT/session environment variables are not LLM settings.
- **Errors:** specify timeout, rate limits, retries/idempotency, malformed or unsafe output, unavailable service, cancellation, duplicate submissions and bounded fallback to scripted prompt. Do not commit a round twice or advance after end. Distinguish output quality from upstream missing/ambiguous speaker attribution.
- **Privacy:** university-approved authorization, consent, data-processing agreement, storage/log retention, encryption, access controls, content minimization and an incident plan are prerequisites for real data. Determine how to handle identifying content in transcript and model output; pseudonyms alone are insufficient. Institutional service configuration and network destinations have not yet been verified.

## Sequence

Follow the ordered recommendations in [PRE_PHASE_8_AUDIT.md](PRE_PHASE_8_AUDIT.md): security and public-audio end-to-end validation, portable reproducible compute baseline, standalone synthetic Phase 8 design, then approved backend integration and independent deployment review. No Phase 8 code was added during this audit.
