# Speech model experiments

The shipped application uses the pinned Turbo CPU profile. Experimental adapted
weights are not silently promoted or bundled. This report records component work
done on 28 November 2026, not a pupil trial or a phone-ready accuracy claim.

## Supervised Small adaptation

A four-GPU LoRA run adapted Collabora's Hindi Whisper Small using 2,192 public
Hindi-English technical speech clips. The run completed 274 updates; 94 development
clips selected update 200. The separate 189-recording evaluation then measured:

| Matched CPU int8 artifact | Word error | Character error |
| ------------------------- | ---------: | --------------: |
| Stock Turbo               |     50.94% |          42.24% |
| Adapted Small             |     39.98% |          30.92% |

The same four-thread runtime, beam 5/Hindi/no hint settings and frozen audio were
used. A separate warm 24-dev-clip latency check measured medians of 4.64 seconds
and 2.27 seconds respectively. These are host measurements, not phone latency.
Artifact size comparisons also include different published/export storage precision.

On 32 previously used FLEURS Hindi recordings, adapted Small had 12.93% WER and
8.00% CER. The published Hindi Small control had 5.90% CER: lower word error must
not hide spelling regressions. The native 175.2 MB Q5 artifact ran on a Pixel 7 Pro
but took about 20.8 seconds median per prerecorded clip. It fits; that speed is not
comfortable evidence for an interactive phone product.

## Compact follow-up

A 55M-class native student supplied a 29.5 MB deployment file. Four independent
one-GPU adaptation trials each completed 600 updates with checkpoints at 100/300/600.
No checkpoint met the predeclared combination of strictly improved code-mixed WER
and non-worsening general-Hindi WER/CER against both native controls. No compact
adaptation was selected; the newly frozen 64 Hindi test clips remained undecoded.

The native student's publisher lists the MUCS source train release in pretraining,
so its MUCS development score may have direct exposure. FLEURS lacks speaker IDs.
The small differences do not establish generalization, a causal learning-rate
result, critical-term accuracy or real classroom usefulness.

## Provenance and interpretation

- MUCS Hindi-English source: https://openslr.org/104 (original CC-BY-SA-4.0).
- Pinned mirror: dianavdavidson/MUCS-Hinglish,
  3c66ee127a7b0e0a746d4df1002858567135edc1.
- Hindi Small base: collabora/whisper-small-hindi,
  c7b7d2c9af0aadeddd655e0bc75652abe3d86822 (CC-BY-4.0).
- FLEURS: https://huggingface.co/datasets/google/fleurs (CC-BY-4.0).
- Compact release: https://huggingface.co/udgamlabs/Shruti,
  11f26f7ccdc0324d623937601fe497efceca6e6e (Apache-2.0).

WER/CER retain Hindi marks and scripts, apply NFC and Latin case folding, replace
punctuation/symbols with spaces and collapse whitespace. Exact case-sensitive
critical text needs separate checks. The original 189 examples are now examined
regression data; repeated analysis is not a fresh blind evaluation. Source grouping
IDs are not independently verified human identities, and public pretraining exposure
cannot be proved absent. No target-pupil or physical TalkBack trial is claimed.

[Recorded aggregates](model-results.json) and [training tools](../training/README.md)
preserve what was measured. Historical frozen caches/checkpoints remain separate;
fresh preparation can differ if a source becomes unavailable. Human task recordings,
phone interaction, spelling and command fidelity must guide the next model decision.
