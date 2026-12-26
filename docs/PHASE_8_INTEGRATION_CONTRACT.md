# Phase 8 integration contract — proposal only

No LLM provider, request schema or integration is implemented in this step. The items below are design requirements, not current behavior.

## Existing integration boundary

`routes/conversation.py:reflect_on_conversation` authenticates the session, fingerprints ordered uploads, reserves the logical action via `session_service.begin_request`, obtains the current scripted prompt and validates request files. It calls the loopback transcription client, validates the still-current round and awaits `conversation_processing.process_round`. That function creates the annotated transcript using `transcript_alignment.align_transcript`, resolves session aliases and calls `llm_ready`, then returns a `ConversationProcessingResult` containing the round-local transcript, annotation, pseudonymous text, matching status and metrics. The route currently makes no ordinary downstream use of the result: `complete_request` commits the next scripted prompt and caches its recovery response, then the internal result falls out of request scope (opt-in public diagnostics are a separate exception). `session_service._response_for` selects `SCRIPTED_PROMPTS` using `prompt_index`.

The proposed integration point is **after `await process_round(...)` and before `session_service.complete_request(...)`**, while the request still owns the claim. Revalidate session, claim and cancellation status after any external await and before commit. The existing `complete_request` currently selects a scripted prompt and caches it, so integrating a generated question requires an explicit, atomic session-service contract change; simply computing a result at this point will not change the response. Do not cache or log the full input or provider payload. A future implementation must design ownership and failure behavior before changing this boundary.

## Proposed minimum input

| Field | Reason / limitation |
| --- | --- |
| Current reflective question | Keeps generation grounded in the active prompt. |
| Current round's pseudonymous transcript | Current-round text only; stable session aliases where reliable. Spoken content itself may still identify people. |
| Per-utterance attribution quality and unknown/ambiguous flags | The current `llm_ready` string alone does not represent all attribution quality, so use a carefully minimized projection of annotated utterances. Do not invent identities. |
| Language | Forward validated current transcription language; handle unsupported or absent language. |
| Policy instructions | Versioned, approved instructions with no embedded credentials. |

Exclude raw audio, vectors, authentication tokens, internal session/participant IDs and prior round transcripts. A pseudonym is not anonymization; sending text to any provider needs separate approval, data protection, endpoint/retention review and lawful research governance. No real provider should be connected merely because a mock interface exists.

## Proposed response and state semantics

Return one validated reflective question and a controlled outcome such as `generated`, `fallback` or `unavailable`; never expose raw provider errors. Apply a length/schema check and a separately designed safety policy. The fallback should be an approved scripted question, not unvalidated model text. Decide and document whether each failure is retryable or commits fallback before implementation; do not silently advance after failure.

| Situation | Proposed handling |
| --- | --- |
| Timeout, invalid/unsafe output, unavailable provider | Discard output, emit controlled category, and either retry without advancing or atomically commit the approved fallback according to a chosen policy. |
| Empty transcript | Avoid provider call; return a controlled no-speech/retry outcome or explicit approved fallback. |
| Insufficient attribution | Preserve UNKNOWN/AMBIGUOUS; avoid identity claims and consider a safe general question. |
| Duplicate request or lost response | Reuse existing session/round/request binding and atomic commit; return the same committed result without repeating generation. Define costs and retries for uncertain upstream calls. |
| Cancellation or end/expiry | Abort where supported, release the claim, discard late output; never resurrect or advance a removed session. |
| Recovery cache | Generated prompts may themselves contain sensitive information. Bound retention, exposure, logs and deletion; the current cached response contains only scripted content, so this is a new privacy decision. |

Mock-provider tests should cover these decisions before any network connection. This proposal does not authorize implementing an LLM, external connection or data collection.
