"""Startup check: is Valve Steam's Streaming Microphone available as the voice changer's output?

  python steam_mic.py           check; if the driver is missing, offer to install it
  python steam_mic.py install   install it without asking (shows the Windows admin prompt)

Exit codes: 0 ready, 1 not installed (declined, disabled or install failed), 3 Steam missing.

"Steam Streaming Microphone" is a Valve driver (WHQL-signed by Microsoft) that
ships with every Steam client in
  C:\\Program Files (x86)\\Common Files\\Steam\\drivers\\Windows10\\x64\\
Steam installs it on demand for Remote Play / Steam Link. It is a loopback:
audio played to "Speakers (Steam Streaming Microphone)" comes out of
"Microphone (Steam Streaming Microphone)". Installing it here does exactly what
Steam does: Windows' own pnputil on the driver files already on this PC.
Not compatible with Steam Link VR, which uses the same device for the headset mic.

The loopback copies raw samples, so both sides must use the same audio format.
A fresh install does not: the speaker side is 48 kHz stereo, the microphone side
44.1 kHz mono, which makes the voice slow and low (about half speed). fix_format()
sets the speaker side to the microphone side's format, as you would by hand in
Sound settings > device Properties > Advanced. No administrator rights needed.
"""
import ctypes
import os
import subprocess
import sys
import time
import winreg

import comtypes
from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
from pycaw.pycaw import AudioUtilities

MIC_ENDPOINT = "Microphone (Steam Streaming Microphone)"
FEED_ENDPOINT = "Speakers (Steam Streaming Microphone)"
READY, NOT_INSTALLED, NO_STEAM = 0, 1, 3
MISSING_STEAM = "MISSING STEAM - install Steam (https://store.steampowered.com) and run this again."


def steam_driver_inf():
    """Path of Steam's microphone driver on this PC, or None if Steam isn't installed."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            winreg.QueryValueEx(k, "SteamPath")
    except OSError:
        return None
    common = os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Common Files", "Steam")
    arch = "arm64" if os.environ.get("PROCESSOR_ARCHITECTURE", "").upper() == "ARM64" else "x64"
    inf = os.path.join(common, "drivers", "Windows10", arch, "SteamStreamingMicrophone.inf")
    return inf if os.path.exists(inf) else None


def endpoints():
    """name -> pycaw AudioDevice for the two Steam mic endpoints (any state)."""
    return {d.FriendlyName: d for d in AudioUtilities.GetAllDevices()
            if d.FriendlyName in (MIC_ENDPOINT, FEED_ENDPOINT)}


def is_active(dev):
    return dev is not None and "Active" in str(dev.state)


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [("wFormatTag", ctypes.c_ushort), ("nChannels", ctypes.c_ushort),
                ("nSamplesPerSec", ctypes.c_uint), ("nAvgBytesPerSec", ctypes.c_uint),
                ("nBlockAlign", ctypes.c_ushort), ("wBitsPerSample", ctypes.c_ushort),
                ("cbSize", ctypes.c_ushort)]


class IPolicyConfig(IUnknown):
    """Windows' interface behind Sound settings > Advanced > Default format.
    Not documented by Microsoft, but stable since Windows 7 and widely used by audio tools."""
    _iid_ = GUID("{f8679f50-850a-41cf-9c72-430f290290c8}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetMixFormat", (["in"], ctypes.c_wchar_p),
                  (["out"], ctypes.POINTER(ctypes.POINTER(WAVEFORMATEX)))),
        COMMETHOD([], HRESULT, "GetDeviceFormat", (["in"], ctypes.c_wchar_p), (["in"], ctypes.c_int),
                  (["out"], ctypes.POINTER(ctypes.POINTER(WAVEFORMATEX)))),
        COMMETHOD([], HRESULT, "ResetDeviceFormat", (["in"], ctypes.c_wchar_p)),
        COMMETHOD([], HRESULT, "SetDeviceFormat", (["in"], ctypes.c_wchar_p),
                  (["in"], ctypes.POINTER(WAVEFORMATEX)), (["in"], ctypes.POINTER(WAVEFORMATEX))),
    ]


CLSID_POLICY_CONFIG = GUID("{870af99c-171d-4f9e-af0d-e63df40c2bc9}")


def _describe(f):
    f = f.contents
    return f"{f.nSamplesPerSec} Hz, {f.nChannels} ch, {f.wBitsPerSample} bit"


def fix_format(mic, feed):
    """Make the speaker side use the microphone side's format. Returns (ok, message)."""
    pc = comtypes.CoCreateInstance(CLSID_POLICY_CONFIG, IPolicyConfig, comtypes.CLSCTX_ALL)
    want, have = pc.GetDeviceFormat(mic.id, 0), pc.GetDeviceFormat(feed.id, 0)
    key = lambda f: (f.contents.nSamplesPerSec, f.contents.nChannels, f.contents.wBitsPerSample)
    if key(want) == key(have):
        return True, ""
    before = _describe(have)
    pc.SetDeviceFormat(feed.id, want, want)
    if key(pc.GetDeviceFormat(feed.id, 0)) != key(want):
        raise OSError("the new format did not stick")
    return True, f"Set {FEED_ENDPOINT} from {before} to {_describe(want)}, to match the microphone side."


def status():
    eps = endpoints()
    mic, feed = eps.get(MIC_ENDPOINT), eps.get(FEED_ENDPOINT)
    if mic and feed:
        if is_active(mic) and is_active(feed):
            try:
                _, note = fix_format(mic, feed)
            except Exception as e:
                return NOT_INSTALLED, (
                    f"Valve Steam's Streaming Microphone has mismatched audio formats and could not be fixed "
                    f"automatically ({e}). In Windows Sound settings > More sound settings, open "
                    f"'{FEED_ENDPOINT}' (Playback) and '{MIC_ENDPOINT}' (Recording) > Properties > Advanced, "
                    "and give both the same default format.")
            return READY, "READY - Valve Steam's Streaming Microphone found." + (f"\n{note}" if note else "")
        return NOT_INSTALLED, ("Valve Steam's Streaming Microphone is installed but disabled: enable both "
                               "'Steam Streaming Microphone' devices in Windows Sound settings.")
    if not steam_driver_inf():
        return NO_STEAM, MISSING_STEAM
    return NOT_INSTALLED, "This requires installing Valve Steam's Streaming Microphone."


def install():
    inf = steam_driver_inf()
    if not inf:
        print(MISSING_STEAM)
        return NO_STEAM
    if ctypes.windll.shell32.IsUserAnAdmin():
        subprocess.run(["pnputil", "/add-driver", inf, "/install"], capture_output=True)
    else:
        # Only pnputil runs elevated: this is the Windows administrator pop-up.
        rc = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", "pnputil.exe", f'/add-driver "{inf}" /install', None, 0)
        if rc <= 32:
            print("Administrator permission was refused; nothing was installed.")
            return NOT_INSTALLED
    for _ in range(30):  # the device appears a few seconds after the driver is added
        time.sleep(1)
        code, msg = status()  # also fixes the audio format of a fresh install
        if code == READY:
            print("Installed. " + msg)
            return READY
    print("The driver was added but the microphone has not appeared yet. Try again in a minute, or restart the PC.")
    return NOT_INSTALLED


def main():
    comtypes.CoInitialize()
    if len(sys.argv) > 1 and sys.argv[1] == "install":
        return install()
    code, msg = status()
    print(msg)
    if code != NOT_INSTALLED or endpoints():  # ready, Steam missing, or just disabled
        return code
    print("It is a free driver made by Valve that already comes with your Steam; it adds a virtual microphone.")
    print("Windows will ask for administrator permission.")
    if input("Install it now? [Y/n] ").strip().lower() not in ("", "y", "yes"):
        print("Not installed. The voice changer needs it to work.")
        return NOT_INSTALLED
    return install()


if __name__ == "__main__":
    sys.exit(main())
