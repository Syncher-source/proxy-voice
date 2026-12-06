"""Proxy Voice: simple live voice changer using Steam Streaming Microphone.

Takes the Windows default microphone, converts the voice with Seed-VC on the
GPU, and plays it into Valve Steam's Streaming Microphone. In any app
choose "Microphone (Steam Streaming Microphone)".

The real-time engine is engine/realtime_vc_engine.py (Seed-VC Realtime, see
engine/SOURCE.md): conversion runs on a worker thread, the audio callback only
moves samples. This file adds a loudness gate, fades around dropouts, the Steam
mic level compensation, and the window.

Everything (code, Python, AI models) lives in this folder.
"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
ENGINE_DIR = os.path.join(ROOT, "engine")
MODELS = os.path.join(ROOT, "checkpoints")
# Keep every model download inside this folder, not in the user profile.
os.environ["HF_HOME"] = os.path.join(MODELS, "huggingface")
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

# pythonw has no console: engine messages and errors go to a log file.
LOG = open(os.path.join(ROOT, "proxy_voice.log"), "w", encoding="utf-8", buffering=1)
sys.stderr = LOG
if sys.stdout is None or "pythonw" in sys.executable.lower():
    sys.stdout = LOG

import json  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
import tkinter as tk  # noqa: E402
import traceback  # noqa: E402
from tkinter import filedialog, messagebox, ttk  # noqa: E402

import steam_mic  # noqa: E402

DEFAULT_VOICE = os.path.join(ROOT, "voices", "ljspeech", "ljspeech_reference.wav")
SETTINGS = os.path.join(ROOT, "proxy_voice_settings.json")
STEAM_FEED = "Speakers (Steam Streaming Microphone)"

# Live settings
ENGINE_CONFIG = dict(
    block_time=0.15,         # s of audio converted per step (GPU time ~75 ms on an RTX 4090)
    crossfade_time=0.04,
    extra_time_ce=2.5,
    extra_time=0.5,
    extra_time_right=0.02,
    diffusion_steps=10,      # quality steps: the maximum; lowered live when the GPU is busy (see STEPS_MIN)
    inference_cfg_rate=0.7,
    max_prompt_length=15.0,  # s of the reference voice used
    sr_type="sr_model",
    sg_hostapi="MME",
)
GATE_DB = -50.0    # mic quieter than this (dBFS) counts as silence...
GATE_HOLD = 0.3    # ...once it lasts this long (s); the engine adds 0.5 s more before muting
STEPS_MIN = 4      # fewest quality steps the app drops to when a game keeps the GPU busy
FADE_MS = 5        # fade around dropouts so they are silent instead of a click
OUTPUT_LEVEL = 0.7  # -3 dB: the converted voice comes out close to full scale


def log(msg):
    LOG.write(time.strftime("%H:%M:%S ") + msg + "\n")


class LoudnessGate:
    """Stand-in for the FunASR speech detector, with the same generate() result
    format: [{"value": [[start_ms, -1]]}] when speech starts, [[-1, end_ms]] when
    it ends. Its state lives here, so the engine's cache resets don't affect it."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.speaking = False
        self.quiet = 0.0
        self.t_ms = 0

    def generate(self, input, cache=None, is_final=False, chunk_size=None, **_):  # noqa: A002
        import numpy as np
        dur_ms = 1000 * len(input) / 16000
        self.t_ms += dur_ms
        loud = 10 * np.log10(np.mean(np.square(input)) + 1e-12) > GATE_DB
        segs = []
        if loud:
            self.quiet = 0.0
            if not self.speaking:
                self.speaking = True
                segs.append([int(self.t_ms), -1])
        elif self.speaking:
            self.quiet += dur_ms / 1000
            if self.quiet >= GATE_HOLD:
                self.speaking = False
                segs.append([-1, int(self.t_ms)])
        return [{"value": segs}]


def make_engine_class():
    """Import the engine (heavy: torch) only when the window is already up."""
    sys.path.insert(0, ENGINE_DIR)
    from realtime_vc_engine import RealtimeVCEngine
    import numpy as np

    class ProxyVoiceEngine(RealtimeVCEngine):
        def __init__(self, args):
            self.out_gain = 1.0
            self.dropouts = 0
            self.input_drops = 0
            self._was_playing = False
            self._last_sample = 0.0
            self.block_times = []  # conversion time per block (s), collected for the log
            self.steps = ENGINE_CONFIG["diffusion_steps"]
            self._recent = []      # recent block times (s) for the step control
            self._warming = False
            super().__init__(args)

        def _create_vad(self):
            return LoudnessGate()

        def _process_block(self, indata):
            self.config.diffusion_steps = self.steps
            t = time.perf_counter()
            out = super()._process_block(indata)
            took = time.perf_counter() - t
            if not self._warming:
                self.block_times.append(took)
                self._adapt_steps(took)
            return out

        def _adapt_steps(self, took):
            """Fewer quality steps when blocks get close to their time budget (a game is
            using the GPU), more again when there is room. Each step costs about the
            same, plus a fixed part worth ~3 steps, so time ~ c * (steps + 3)."""
            budget = self.block_frame / self.config.samplerate
            r = self._recent
            r.append(took)
            del r[:-20]
            hi = ENGINE_CONFIG["diffusion_steps"]
            new = self.steps
            if self.steps > STEPS_MIN and (took > 0.95 * budget or (len(r) >= 4 and sorted(r[-4:])[1] > 0.8 * budget)):
                new = max(STEPS_MIN, self.steps - 2)
            elif self.steps < hi and len(r) == 20:
                up = min(hi, self.steps + 2)
                if sorted(r)[15] * (up + 3) / (self.steps + 3) < 0.75 * budget:
                    new = up
            if new != self.steps:
                log(f"quality steps {self.steps} -> {new} (conversion {took * 1000:.0f} ms of {budget * 1000:.0f} ms)")
                self.steps = new
                r.clear()

        def _prepare_buffers(self):
            super()._prepare_buffers()
            # Warm up: the first conversion after a start or a voice change takes
            # ~0.7 s (GPU warm-up, processing the voice). Done live, it overflows the
            # input queue and the stream loses its safety margin for good. So convert
            # one silent block now, then build fresh buffers.
            self._warming = True  # the warm-up block is slow by nature: not used for the step control
            self._process_block(np.zeros(self.block_frame, dtype=np.float32))
            self._warming = False
            super()._prepare_buffers()
            self.vad_model.reset()
            self._fade = np.linspace(0.0, 1.0, max(1, int(self.config.samplerate * FADE_MS / 1000)),
                                     dtype=np.float32)
            self._was_playing = False
            self._last_sample = 0.0

        def _audio_callback(self, indata, outdata, frames, times, status):
            with self._ring_lock:
                if self._in_avail + frames > len(self._in_ring):
                    # The engine would drop the NEWEST mic audio, delaying every later
                    # block for good. Drop the oldest block instead: the worker skips
                    # ahead to current speech and the timing margin is restored.
                    drop = self.block_frame
                    self._in_r = (self._in_r + drop) % len(self._in_ring)
                    self._in_avail -= drop
                    self.input_drops += 1
                    # That audio will never be converted, so the output it would have
                    # produced must not be owed either. Without this, the debt for the
                    # late audio can never be paid back and the output stays silent
                    # for good after one long hiccup.
                    self._out_debt = max(0, self._out_debt - drop)
            debt_before = self._out_debt
            super()._audio_callback(indata, outdata, frames, times, status)
            underrun = self._out_debt > debt_before
            n = min(len(self._fade), frames)
            if underrun:
                # Converted audio was late: ramp from the last played sample down to
                # silence instead of jumping to zero (a jump is the click).
                if self._was_playing:
                    self.dropouts += 1
                    outdata[:n] = (self._last_sample * self._fade[::-1][:n])[:, None]
                self._was_playing = False
            else:
                if not self._was_playing:
                    outdata[:n] *= self._fade[:n, None]  # back from a dropout: fade in
                self._was_playing = True
            outdata *= self.out_gain  # cancel the Steam mic's own level boost
            np.clip(outdata, -1.0, 1.0, out=outdata)
            self._last_sample = float(outdata[-1, 0]) / self.out_gain if self.out_gain else 0.0

    return ProxyVoiceEngine


class Proxy:
    """Picks the devices and drives the engine."""

    def __init__(self):
        self.engine = None
        self.mic_name = ""

    def load(self):
        os.chdir(ROOT)  # the engine keeps its model downloads in ./checkpoints
        import torch
        if not torch.cuda.is_available():
            raise RuntimeError("No NVIDIA GPU with CUDA was found.")

        class Args:
            gpu = 0
            fp16 = True
            checkpoint_path = None
            config_path = None

        self.engine = make_engine_class()(Args())

    @staticmethod
    def list_mics():
        """(names of the active microphones except Steam's, the Windows default among them or None)."""
        from pycaw.constants import DEVICE_STATE, EDataFlow
        from pycaw.pycaw import AudioUtilities
        try:
            default_id = AudioUtilities.GetMicrophone().GetId()
        except Exception:  # noqa: BLE001
            default_id = None
        coll = AudioUtilities.GetDeviceEnumerator().EnumAudioEndpoints(
            EDataFlow.eCapture.value, DEVICE_STATE.ACTIVE.value)
        mics = [AudioUtilities.CreateDevice(coll.Item(i)) for i in range(coll.GetCount())]
        mics = [m for m in mics if m.FriendlyName and m.FriendlyName != steam_mic.MIC_ENDPOINT]
        names = sorted(m.FriendlyName for m in mics)
        default = next((m.FriendlyName for m in mics if m.id == default_id), None)
        return names, default

    @staticmethod
    def pick_devices(mic):
        """(input name, output name) as MME lists them, for the chosen microphone."""
        import sounddevice as sd
        if not mic:
            raise RuntimeError("No microphone selected. Plug in or turn on your microphone and choose it.")
        sd._terminate()
        sd._initialize()
        mme = next(i for i, a in enumerate(sd.query_hostapis()) if a["name"] == "MME")
        devs = [d for d in sd.query_devices() if d["hostapi"] == mme]
        # MME cuts names at 31 characters
        inp = next((d["name"] for d in devs if d["max_input_channels"] and mic.startswith(d["name"][:31])), None)
        out = next((d["name"] for d in devs if d["max_output_channels"] and d["name"].startswith(STEAM_FEED[:31])),
                   None)
        if inp is None:
            raise RuntimeError(f"Microphone not found: {mic}")
        if out is None:
            raise RuntimeError("Valve Steam's Streaming Microphone was not found.")
        return inp, out

    @staticmethod
    def steam_mic_gain():
        """Linear factor that cancels the Steam mic's own level boost (+30 dB at 100%)."""
        from pycaw.pycaw import AudioUtilities
        for d in AudioUtilities.GetAllDevices():
            if d.FriendlyName == steam_mic.MIC_ENDPOINT:
                try:
                    return 10 ** (-d.EndpointVolume.GetMasterVolumeLevel() / 20)
                except Exception:  # noqa: BLE001
                    break
        return 10 ** (-30 / 20)

    def start(self, voice_path, mic):
        e = self.engine
        inp, out = self.pick_devices(mic)
        self.mic_name = mic
        e.update_devices("MME")
        e.set_config(reference_audio_path=voice_path, sg_input_device=inp, sg_output_device=out, **ENGINE_CONFIG)
        e.out_gain = OUTPUT_LEVEL * self.steam_mic_gain()
        e.dropouts = 0
        log(f"start: mic '{self.mic_name}' -> '{out}', gain {e.out_gain:.4f}, voice {voice_path}")
        e.start_stream()

    def set_voice(self, voice_path):
        # Restart so the new voice is processed during the warm-up, not live.
        self.stop()
        self.start(voice_path, self.mic_name)

    def stop(self):
        if self.engine is not None:
            self.engine.stop_stream()

    @property
    def running(self):
        e = self.engine
        return e is not None and e.stream is not None and e.stream.active


class App:
    def __init__(self, root):
        self.root = root
        self.proxy = Proxy()
        self.loaded = False
        self.load_error = None
        root.title("Proxy Voice")
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.close)

        frm = ttk.Frame(root, padding=14)
        frm.grid()
        ttk.Label(frm, text="Voice:").grid(row=0, column=0, sticky="w")
        self.voice = tk.StringVar(value=self._saved_voice())
        ttk.Entry(frm, textvariable=self.voice, width=48, state="readonly").grid(row=0, column=1, padx=6)
        self.browse_btn = ttk.Button(frm, text="Change…", command=self.browse)
        self.browse_btn.grid(row=0, column=2)

        ttk.Label(frm, text="Microphone:").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.mic = tk.StringVar()
        self.mic_box = ttk.Combobox(frm, textvariable=self.mic, width=45, state="readonly",
                                    postcommand=self.refresh_mics)
        self.mic_box.grid(row=1, column=1, padx=6, pady=(8, 0), sticky="w")
        self.mic_box.bind("<<ComboboxSelected>>", lambda _e: self._save_settings())
        self.refresh_mics(initial=True)

        btns = ttk.Frame(frm, padding=(0, 12, 0, 6))
        btns.grid(row=2, column=0, columnspan=3)
        self.start_btn = ttk.Button(btns, text="Start proxy", width=18, command=self.start, state="disabled")
        self.stop_btn = ttk.Button(btns, text="Stop proxy", width=18, command=self.stop, state="disabled")
        self.start_btn.grid(row=0, column=0, padx=8)
        self.stop_btn.grid(row=0, column=1, padx=8)

        self.status = tk.StringVar(value="Checking the virtual microphone…")
        ttk.Label(frm, textvariable=self.status, wraplength=470, justify="center").grid(row=3, column=0, columnspan=3)

        root.after(100, self.startup)

    # ---- settings ------------------------------------------------------
    @staticmethod
    def _settings():
        try:
            with open(SETTINGS, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _saved_voice(self):
        path = self._settings().get("voice")
        return path if path and os.path.exists(path) else DEFAULT_VOICE

    def _save_settings(self):
        try:
            with open(SETTINGS, "w", encoding="utf-8") as f:
                json.dump({"voice": self.voice.get(), "mic": self.mic.get()}, f)
        except OSError:
            pass

    def refresh_mics(self, initial=False):
        """Fill the microphone list; keep the current choice (or the saved one) if still there."""
        try:
            names, default = Proxy.list_mics()
        except Exception:  # noqa: BLE001
            log(traceback.format_exc())
            names, default = [], None
        self.mic_box["values"] = names
        want = self._settings().get("mic") if initial else self.mic.get()
        if want not in names:
            want = default if default in names else (names[0] if names else "")
        self.mic.set(want)

    # ---- startup: Steam mic check, then load the AI model --------------
    def startup(self):
        code, msg = steam_mic.status()
        log(msg)
        if code == steam_mic.NO_STEAM:
            messagebox.showerror("Proxy Voice", "Steam is missing.\n\nThis app uses Valve Steam's Streaming "
                                 "Microphone, which comes with Steam. Install Steam and start this again.")
            return self.close()
        if code != steam_mic.READY:
            if steam_mic.endpoints():  # installed but disabled
                messagebox.showerror("Proxy Voice", msg)
                return self.close()
            ok = messagebox.askyesno(
                "Proxy Voice",
                "This requires installing Valve Steam's Streaming Microphone.\n\n"
                "It is a free driver made by Valve that already comes with your Steam; "
                "it adds a virtual microphone.\n\nWindows will ask for administrator permission.\n\nInstall it now?")
            if not ok or steam_mic.install() != steam_mic.READY:
                messagebox.showerror("Proxy Voice", "Valve Steam's Streaming Microphone is not installed, "
                                     "so the voice changer cannot work.")
                return self.close()
        first_run = not os.path.isfile(os.path.join(MODELS, "verified.json"))
        self.loading_text = ("Downloading the AI voice models (first time only, about 1.5 GB)" if first_run
                             else "Loading the AI voice model")
        self.loading_since = time.time()
        self.status.set(self.loading_text + "…")
        threading.Thread(target=self._load, daemon=True).start()
        self.root.after(300, self._wait_loaded)

    def _load(self):
        try:
            self.proxy.load()
            self.loaded = True
        except Exception:  # noqa: BLE001
            self.load_error = traceback.format_exc()
            log(self.load_error)

    def _wait_loaded(self):
        if self.loaded:
            self.status.set("Ready. Press Start proxy.")
            self.start_btn.config(state="normal")
        elif self.load_error:
            self.status.set("Could not load the AI model. Details in proxy_voice.log")
        else:
            self.status.set(f"{self.loading_text}… {time.time() - self.loading_since:.0f} s")
            self.root.after(300, self._wait_loaded)

    # ---- buttons -------------------------------------------------------
    def browse(self):
        path = filedialog.askopenfilename(
            title="Choose a voice (a clean recording of 5-30 seconds)",
            initialdir=os.path.dirname(self.voice.get()),
            filetypes=[("Audio", "*.wav *.mp3 *.flac *.ogg *.m4a"), ("All files", "*.*")])
        if not path:
            return
        self.voice.set(os.path.normpath(path))
        self._save_settings()
        if self.proxy.running:
            self.proxy.set_voice(self.voice.get())

    def start(self):
        code, msg = steam_mic.status()  # also re-checks the Steam mic's audio format
        log(msg)
        if code != steam_mic.READY:
            messagebox.showerror("Proxy Voice", msg)
            return
        try:
            self.proxy.start(self.voice.get(), self.mic.get())
        except Exception as e:  # noqa: BLE001
            log(traceback.format_exc())
            self.proxy.stop()
            messagebox.showerror("Proxy Voice", f"Could not start:\n\n{e}")
            return
        self.start_btn.config(state="disabled")
        self.stop_btn.config(state="normal")
        self.mic_box.config(state="disabled")
        self.status.set(f"ON - speak into: {self.proxy.mic_name}\n"
                        "In your app select the microphone: Microphone (Steam Streaming Microphone)")
        self.root.after(1000, self._watch)

    def _watch(self):
        if self.stop_btn["state"] == "disabled":
            return
        if not self.proxy.running:
            self.stop()
            self.status.set("Stopped: the audio device went away. Press Start proxy to try again.")
            return
        self._watch_n = getattr(self, "_watch_n", 0) + 1
        if self._watch_n % 10 == 0:  # every 10 s: how the conversion keeps up
            e = self.proxy.engine
            bt, e.block_times = e.block_times, []
            if bt:
                ms = sorted(t * 1000 for t in bt)
                log(f"perf: {len(ms)} blocks, conversion median {ms[len(ms) // 2]:.0f} ms, max {ms[-1]:.0f} ms "
                    f"(budget {e.block_frame / e.config.samplerate * 1000:.0f} ms) | dropouts {e.dropouts}, "
                    f"mic blocks skipped {e.input_drops} | quality steps {e.steps}")
        self.root.after(1000, self._watch)

    def stop(self):
        self.proxy.stop()
        self.stop_btn.config(state="disabled")
        self.start_btn.config(state="normal" if self.loaded else "disabled")
        self.mic_box.config(state="readonly")
        self.status.set("OFF. Press Start proxy.")

    def close(self):
        try:
            self.proxy.stop()
        finally:
            self.root.destroy()
            LOG.flush()
            os._exit(0)  # don't wait for the model-loading thread


if __name__ == "__main__":
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on high-DPI screens
    except (AttributeError, OSError):
        pass
    import comtypes
    comtypes.CoInitialize()
    root = tk.Tk()
    App(root)
    root.mainloop()
