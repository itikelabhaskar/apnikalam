# Release notes

## 0.4.1

After recovering a lost acknowledgement, the local recovery copy now receives the
latest server text before its pending event is cleared. A Stop at that boundary
therefore retains current text even when the following Resume never finishes.
The server copy and frozen receipts are unchanged. A controller-function regression
checks that exact interruption alongside the existing recorder/audio checks.

## 0.4.0

Speech enters an editable draft without repeating each sentence. Optional
read-back confirmation lives in Settings and starts off. Final assignment review
and delivery remain separate; later edits never change delivered receipts.

Complete voice intents are recognised before answer text, with bounded support
for observed wake-word mishearings. Next question advances, or opens review at the
end. Supported send phrases first open review when no reviewed copy is pending.
This is a finite command grammar, not unrestricted conversational understanding.

The header uses an original pen-nib mark, visible hover/focus controls, a
light-dismiss Help popover and a Settings dialog. Both panels have labelled close
actions. Settings groups language, accessibility, read-back and saved-work controls.
Saved-work, receipt and error messages can close without deleting content. Draft
sentence removal is labelled, reversible through Undo, and independent of receipts.

Controller checks distinguish the normal draft flow from the optional read-back
flow. Generated voice/model probes retain their raw misrecognitions; human speech,
subjective pronunciation and physical assistive-technology trials remain open.

Verification on 29 November 2026: 123 domain/API checks, 88 isolated browser checks,
three running-stack neural-speech/recorder checks and both Node audio checks passed.
Installed Brave passed explicit playback, visible header hover, outside dismissal
and narrow large-text checks in a disposable context. These checks do not establish
human command accuracy, physical audio output or full WCAG conformance.

## 0.3.1

Explicit Listen, Read again, spelling and voice-help actions play on request even
when screen-reader mode is enabled. The setting continues to mute automatic
narration, and explicit playback never starts a microphone in that mode.
Previously, a saved screen-reader preference could make Listen silently do nothing.

The Teacher workspace, receipts, feedback and CSV export open directly without a
password. Same-origin write checks remain; this is a trusted local prototype.

The installed Brave browser was exercised with a separate test profile: the
previous screen-reader path produced no audio source, while the corrected path
started a nonzero4.2-second neural clip and retained the narration preference.
This validates browser playback, not a claim that a person's physical audio output
was heard by the test runner.

## 0.3.0

Writing opens directly on a question, without a name or assignment chooser.
English, Hindi and Roman Hindi settings control new recognition and guidance.
Approved text stays literal. Roman Hindi conversion is a reviewed phonetic
proposal and retains its source pronunciation when available.

Kokoro-82M replaces the previous audible speech engine. English and Hindi prepare
locally from pinned, checksum-verified public files. There is no robotic audio
fallback or paid API requirement. The main screen remains available during setup.

The interface groups language/display/narration preferences, makes microphone
states and pending decisions clear, and keeps Stop independent from approval.
Explicit tab ownership protects recordings. Missing server work can be archived
locally, including pending text and a retained WAV, before starting a new exercise.
Teacher-generated writing links preserve direct entry for assigned questions.

Verification on 29 November 2026:

- 97 unit checks passed in the built image with networking disabled.
- 73 isolated browser checks passed, including the three-language axe scans,
  keyboard/focus, large-text reflow, recording/approval/recovery and teacher handoff.
- Two running-stack checks passed for actual neural speech and a generated English
  microphone recording through the recorder, recognizer and exact teacher print.
- Both Node PCM/worklet boundary checks passed; formatting, lint, dependency and
  Compose validation passed.

Generated audio and scripted recognition are engineering evidence. Fresh human
speech, subjective voice comprehension, acoustic echo and physical screen-reader
trials remain necessary. These checks establish neither educational outcomes nor
complete WCAG conformance. Model adaptation results remain separately bounded in
[the model report](model-experiments.md).
