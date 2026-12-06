# Where this code comes from

This folder is a trimmed copy of **Seed-VC Realtime** by jiaheguo521:

- Repository: https://github.com/jiaheguo521/seed-vc-realtime
- Commit: `58d0ca372cc76f60a798d9f84611f053f9029f3a` (2026-07-16)
- License: GPL-3.0, see `LICENSE` in this folder.

That project is itself a fork of **Seed-VC** by Plachtaa
(https://github.com/Plachtaa/seed-vc, GPL-3.0). Seed-VC was archived on
2025-11-21; its last commit is `51383ef` (2025-04-20). The AI model code is the
original Seed-VC work. The fork reworked the real-time audio path: the conversion
runs on a worker thread, and the audio callback only moves samples through ring
buffers.

The code is copied here, not linked as a submodule, so it keeps working if either
repository disappears. GitHub's "Download ZIP" also leaves submodules out.

## Kept

`realtime_vc_engine.py`, `hf_utils.py`, `configs/hifigan.yml`, and these files
from `audio_modules/`: `audio.py`, `commons.py`, `diffusion_transformer.py`,
`encodec.py`, `flow_matching.py`, `length_regulator.py`, `wavenet.py`,
`campplus/`, `hifigan/`.

That is everything the real-time model (`DiT_uvit_tat_xlsr_ema.pth` with the
HiFT vocoder) needs.

## Left out

The GUI (`real-time-gui.py`), README, requirements, examples, assets, the other
model presets, and `audio_modules/` `bigvgan`, `openvoice`, `v2`,
`astral_quantization`, `rmvpe.py`.

## Changed (marked `[ProxyVoice patch]` in the code)

1. `realtime_vc_engine.py`: the FunASR speech detector is no longer created
   inline in `__init__`. It is created in a new method, `_create_vad()`, which
   also does the `from funasr import AutoModel` import. Proxy Voice overrides
   that method with a lightweight loudness gate, so FunASR and ModelScope are not
   needed. The detector was also too slow for live use: about 170 ms per 150 ms
   block on an RTX 4090.
2. `hf_utils.py`: rewritten. Every model file must be listed in
   `models.lock.json` with an exact Hugging Face commit and its SHA-256; it is
   downloaded at that commit and checked before use. Unlisted files are
   refused, and a file that does not match is deleted.
3. `realtime_vc_engine.py`: the speech-feature model (wav2vec2-xls-r-300m) is
   loaded from that pinned, verified download instead of the latest version.

## Added

- `models.lock.json`: the 7 model files, with repository, commit and SHA-256.
- `requirements.txt` / `requirements.lock`: the Python packages; the lock pins
  every file by SHA-256 and is what `setup.ps1` installs.
- `setup.ps1`: the first-run installer.
