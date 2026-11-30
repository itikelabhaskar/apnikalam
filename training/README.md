# Optional speech-adaptation tools

These tools are separate from the keyless application. Docker startup never
installs PyTorch, downloads the training corpus or requires a training GPU.
Use a separate Python environment. The recorded CUDA run used PyTorch 2.7.1 with
CUDA 12.6 plus the versions in requirements.txt. Install a compatible PyTorch build
for your own machine separately; no cluster account or credential is included.

The protocol in run-config.json was frozen before training, so its initial phone
status reflects that earlier checkpoint. Current measured results and limits are
in ../docs/model-experiments.md. Original model and corpus licences still apply;
weights, raw corpus recordings, private voices and historical caches are not bundled.

Copy this folder into an empty experiment directory as source/; the preparation
and training commands expect EXPERIMENT/source/run-config.json. Run:

    python source/prepare.py --root EXPERIMENT
    torchrun --standalone --nproc_per_node=4 source/train.py --root EXPERIMENT --attempt attempt1 --lr 0.0001
    python source/select_export.py --root EXPERIMENT

Use four actually allocated GPUs. The trainer checks the distributed world size.
Preparation pins public sources, checks source changes/duplicates and freezes a
manifest. Selection uses development data only. Do not use test output to change
weights, decoding or success criteria. Keep caches and failed artifacts separately.
The exact historical evaluation depends on its retained frozen manifest/audio,
not merely re-querying a live source later. No teacher pseudo-labels are substituted
for reviewed gold text.

cpu_benchmark.py evaluates an exported artifact; compare.py checks paired identity
before comparison; metrics.py preserves script-sensitive scoring. Training is
optional research tooling, not a claim that an adapted model is the shipped default.

CPU-only classroom research tools do not require those training dependencies:
`context_eval.py` scores paired transcripts for lesson terms and misleading
context; `correction_candidates.py` prepares explicitly consented recognition
repairs for audio review. See [the contracts, examples and roadmap](../docs/classroom-roadmap.md).
