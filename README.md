# Proxy Voice

Your speech is re-spoken in a different voice by the Seed-VC neural model.

> [!IMPORTANT]
> **Disclaimer: this won't work with software that already uses the Steam Streaming
> Microphone,** such as **Steam Link**, **Steam Remote Play** and **Remote Play Together**. 

Can be execute directly from this folder, python and others library needed will be download 
locally at first execution. If Steam Streaming Microphone is not installed, it will be (one
administrator prompt); if it is installed but disabled, you will be asked to enable it in
the Windows Sound settings.

## Requirements

- Windows 10 or 11, 64-bit
- An NVIDIA GeForce RTX graphics card, 20 series or newer (RTX 50 series: NVIDIA driver 570 or newer)
- Steam installed (it provides the Steam Streaming Microphone driver)
- About 10 GB of free disk space for the first run, see below

## Install

1. Download the zip from GitHub and unzip it into a **short folder path**, for example
   `C:\ProxyVoice`. The folder path can be at most 110 characters: Windows limits file
   paths to 260, and the AI libraries go deep inside the folder. `ProxyVoice.bat` checks
   this before downloading anything.
2. Double-click **`ProxyVoice.bat`**. Windows may warn that the file comes from the
   internet: choose **More info → Run anyway** (or **Run**).
3. The first run opens a console window and downloads Python and the AI libraries into
   the folder. This takes several minutes. Then the app window opens and downloads the
   AI voice models.
4. If Valve's Steam Streaming Microphone is not installed yet, the app offers to install
   it from your own Steam folder. Windows asks for administrator permission once.

## How to use

![Proxy Voice running](docs/screenshot.png)

1. Start **`ProxyVoice.bat`** and wait for **Ready**.
2. Choose your real **Microphone** in the app.
3. Press **Start proxy**.
4. In the app you talk in (Discord, VRChat, OBS, a game…), select the microphone
   **Microphone (Steam Streaming Microphone)**.
5. Speak: the other app hears the converted voice, about 0.4 s late. When you are
   silent, the proxy sends silence.

To use another voice, press **Change…** and pick a clean recording of one person speaking,
5–30 seconds long. Press **Stop proxy**, or close the window, to stop.

To hear yourself, open Windows **Sound settings → More sound settings → Recording**,
open **Microphone (Steam Streaming Microphone) → Properties → Listen**, tick
**Listen to this device** and pick your headphones. Use headphones, not speakers.

## Space required

The first run downloads about **5 GB**: about 3.6 GB of Python and AI libraries
(PyTorch alone is 3.3 GB) and 1.5 GB of AI voice models.

- **During the first-run setup:** about **10 GB free** (temporary files are deleted at the end).
- **Once installed:** about **7.5 GB** in this folder.

The default target voice is the **LJSpeech** narrator, a public-domain dataset voice, can 
be changed suppling clips of another voice.

## How it works

```
your voice → content → (+ target voice) → spectrogram → audio → Steam Streaming Microphone
```

Four AI models run in a chain on your GPU, about every 0.16 s:

| Step | Model | What it does |
|---|---|---|
| your voice → content | wav2vec2-xls-r-300m (Meta) | Turns your speech into *what* is said (sounds, syllables, timing), dropping *who* says it |
| target voice | CAMPPlus (FunASR) | Condenses the reference recording into a short voice fingerprint |
| content + target voice → spectrogram | Seed-VC DiT | Generates your words as spoken by the target voice |
| spectrogram → audio | HiFT vocoder (CosyVoice) | Turns the spectrogram into sound |

The result is played into the Steam Streaming Microphone, which other apps use as a
normal microphone.

Every download is pinned: the Python packages by the SHA-256 of each file
(`engine/requirements.lock`), the AI models by an exact Hugging Face commit and SHA-256
(`engine/models.lock.json`). Anything that doesn't match is refused.

## Limits

The voice is rebuilt in the target voice, which in our tests also changed how the accent
sounds. What always passes through unchanged is *how* you speak: speaking rate, pauses,
rhythm and word choice. People who know you well may still recognize you from those.

The conversion shares the graphics card with your game. When the game keeps the GPU busy
(a crowded VR world, for example), the app lowers the conversion quality on its own to stay
live, and raises it again when there is room. If even the lowest quality can't keep up, the
microphone goes silent instead of crackling.

Tested on a RTX 4090.

## Uninstall

Delete the folder. Nothing else was installed, except the Steam Streaming Microphone
driver, which belongs to Steam and is also used by Steam Link and Remote Play. To remove
it as well: Device Manager → Sound, video and game controllers → **Steam Streaming
Microphone** → Uninstall device, ticking "Attempt to remove the driver for this device".

## Credits and licences

Proxy Voice is released under the **GPL-3.0** licence (see `LICENSE`).

- **Engine:** [Seed-VC](https://github.com/Plachtaa/seed-vc) by Plachtaa (GPL-3.0), via the
  real-time fork [seed-vc-realtime](https://github.com/jiaheguo521/seed-vc-realtime) by
  jiaheguo521 (GPL-3.0). See `engine/SOURCE.md` for what was copied and changed.
- **AI models**, downloaded on first run:
  - [Seed-VC](https://huggingface.co/Plachta/Seed-VC) voice conversion model (GPL-3.0)
  - [wav2vec2-xls-r-300m](https://huggingface.co/facebook/wav2vec2-xls-r-300m) by Meta (Apache-2.0)
  - [CAMPPlus](https://huggingface.co/funasr/campplus) by FunASR (Apache-2.0)
  - HiFT vocoder from [CosyVoice-300M](https://huggingface.co/FunAudioLLM/CosyVoice-300M) (Apache-2.0)
- **Default voice:** the [LJ Speech dataset](https://keithito.com/LJ-Speech-Dataset/) by
  Keith Ito and Linda Johnson, public domain.
- **Virtual microphone:** Valve's Steam Streaming Microphone driver, part of Steam (not
  included here).
- **Installer:** [uv](https://github.com/astral-sh/uv) by Astral (MIT / Apache-2.0),
  downloaded during setup and deleted afterwards.
