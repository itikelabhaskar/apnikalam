# From writing support to a classroom assistant

Apni Kalam starts with one complete task: hear a question, dictate an answer,
repair its exact words, review and send the chosen copy. The longer-term goal is
an accessible classroom assistant that helps learners use lessons and complete
their own work. Learners and educators should shape each extension.

## Code available today

| Capability                                                     | Source                                                                  | How it is checked                                                                                 |
| -------------------------------------------------------------- | ----------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------- |
| Voice task navigation, exact repairs and a separate final Send | `server/turns.py`, `server/words.py`, `web/app.js`                      | Domain/API, controller, recovery and synthetic microphone tests                                   |
| Reviewed teacher copy, separate notes and exports              | `server/db.py`, `server/main.py`                                        | Immutable snapshot, note retry, print and CSV checks                                              |
| Four-GPU supervised Small adaptation and model comparison      | `training/train.py`, `training/select_export.py`, `training/compare.py` | Frozen development selection and recorded artifact-level comparisons                              |
| Lesson-context evaluation                                      | `training/context_eval.py`                                              | Term/script boundaries, misleading context, paired timings and input validation                   |
| Opt-in correction candidate preparation                        | `training/correction_candidates.py`                                     | Explicit consent/approval/reason gates, precise span grafting and exclusion of unrelated rewrites |

The research utilities below are CPU-only, dependency-free Python programs.
They are optional and do not change application startup or its default model.

## Evaluate context as well as transcription

Wispr's public [Canto](https://wisprflow.ai/canto) and
[Canto-2](https://wisprflow.ai/canto-2) reports describe correction-aware training
and the trade-off between recovering a supplied term and inserting a misleading
one. Our own evaluator makes those two outcomes visible in paired transcripts.
It is an independent evaluation utility, not a reproduction of Entity-GRPO or
attention-shaping training.

From the repository root:

```sh
python training/context_eval.py training/examples/context-contract.json --output context-report.json
```

The included three examples are authored, synthetic contract fixtures. Their
results test the evaluator; they are not model accuracy, user or latency evidence.
The report always carries the declared dataset kind and input SHA-256.

For real experiments, supply a JSON object with `dataset_kind` (`public_audio`
or `consented_field`) and a `cases` list. Each case has a unique `id`, `reference`,
`baseline` and `contextual` transcript for the same recording. An `expected_terms`
list contains phrases actually in the reference; `distractors` contains supplied
context phrases absent from it. Keep model, decoder, audio and segmentation
fixed outside the intervention. Freeze the evaluation set before comparing.

The output includes script-preserving WER/CER, term-entry recall and an additional
case-sensitive whitespace-token recall. Each term is counted once per labelled
case, regardless of repetitions. Normalized matching uses whole token sequences,
so `Mars` does not match `Marshall` and `प्रकाश` does not match `प्रकास`.
The stricter token measure also distinguishes case and attached punctuation.

The distractor denominator includes only terms absent from both gold and the
baseline. It measures newly introduced contextual errors; already-wrong baseline
terms are counted separately. Empty denominators remain null.

Optional `baseline_turn_ms` and `contextual_turn_ms` must both be supplied for the
same case and represent speech-end to read-back-start. The tool reports their
median and nearest-rank p95. It does not record clocks or inspect audio; these
timings must come from a separately instrumented real run. Missing timings stay
null, and these values must not be labelled as decoder-only measurements.

## Prepare correction candidates with permission

The application does not automatically collect pupil corrections for training.
This separate offline utility accepts explicitly annotated records, retains only
consented and approved recognition errors, and creates candidates for audio review:

```sh
python training/correction_candidates.py consented-repairs.json --output candidates.json
```

Input is a JSON list. An eligible record has `consent: true`, `approved: true`,
`reason: "recognition_error"`, an opaque `sample_id`, the recording's declared
64-character lowercase `audio_sha256`, its `transcript`, and a `span` containing
`start`, `end` and `replacement`. Offsets are Python Unicode code-point indices,
start-inclusive/end-exclusive on the original string; they are not JavaScript
UTF-16 offsets. The script changes only that selected span. A separate rewritten
document is never used as a training reference.

Learner rewrites, unknown reasons and missing consent/approval are excluded.
The utility trusts those annotations and the supplied digest; it neither verifies
the recording nor proves that a change was a recognition error. Every output
retains `requires_audio_review: true`. Listen, align and approve the candidate
before it can become gold training data. Only sample ID, digest and candidate text
are exported; arbitrary identity fields are not copied.

## Next milestones

1. **Classroom speech:** collect permissioned fresh Hindi/English utterances,
   compare the normal tool stack, and measure independent task completion,
   spelling, accidental command capture and response-time tails.
2. **Smaller offline recognition:** evaluate adaptation/quantization on classroom
   terms and real phones. The completed Small work is documented in
   [model experiments](model-experiments.md); the current app uses Turbo.
3. **Lesson-aware assistant:** add authorized lesson import and source-linked
   reading/navigation, then evaluate a tool-selecting planner behind the existing
   server action contracts. The learner continues to approve consequential work.
   The current task controller is implemented; lesson retrieval, OCR and an LLM
   planner are future extensions.
4. **Classroom captions:** co-design a distinct Hindi/English live-caption view
   with Deaf and hard-of-hearing learners, then measure readability, delay and
   speaker changes. This mode is a future feature, not current product behavior.

## Community rollout

Approach a school or accessibility organisation and work with a special educator
to invite 5-10 learners, with appropriate permission. A planned six-week homework
pilot would compare each learner's usual workflow with Apni Kalam and check the
teacher's received copy. Recruit across different accessibility preferences,
publish accessible setup/support materials, and use partner introductions only
after demonstrating value. No partner or pupil outcome is claimed by this plan.

Code is MIT licensed; model/data/font licences remain separate. A school rollout
also needs agreed access control, retention, support and device arrangements.
