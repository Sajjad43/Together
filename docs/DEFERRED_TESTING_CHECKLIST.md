# Deferred verification checklist

These items were not performed in Step 7.9F.6. Mocked tests do not replace them.

- [ ] **7.9E.1A local memory limitation:** on suitably resourced hardware, run the previously authorized public-audio flow without disabling memory safeguards; historical live HTTP processing ended at insufficient-memory 503.
- [ ] **7.9E.2:** obtain separate authorization before physical microphone testing; verify acquisition, indicators, pauses, retries, release and end-to-end response.
- [ ] Exercise real browsers and target tablets, including permission denial, backgrounding, disconnect, expiry and recovery.
- [ ] Evaluate real natural, overlapping, interrupted and noisy conversation recognition and attribution, including unknown/ambiguous speakers.
- [ ] Evaluate voice matching on representative independent consenting participants, including demographic and recording-condition diversity; prior small audiobook benchmark is not a population accuracy estimate.
- [ ] Verify real full-stack, multi-round local audio processing and expected cleanup on supported resource-constrained machines, with actual model and sufficient RAM.
- [ ] Assess process shutdown/crash leftovers, Windows ACLs, OS/browser memory, log sinks, local service access and outbound traffic through approved non-destructive procedures.
- [ ] Resolve the single-process session architecture before multi-worker or multi-instance deployment; test concurrency and shared-state design.
- [ ] Reproduce all three Python environments from reviewed platform-specific dependency files and separately provision/verify/licence model assets. Snapshots are not hash-locked builds.
- [ ] Design consent, institutional authorization, governance, data minimization, access, retention/deletion, audit, incident handling and research-specific storage before collecting real family data.
- [ ] Complete institutional hosting, security, legal/privacy and service-provider review before deployment or external transfer.
- [ ] Define and test Phase 8 input/output, safety, fallback, cancellation, idempotency and generated-prompt retention before a provider is connected.

No Argon migration, GPU execution, LLM implementation or real microphone work is included in this step.
