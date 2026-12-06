"""Model downloads from Hugging Face, pinned and verified.

[ProxyVoice patch] The original downloaded the latest version of each file.
Here every file must be listed in models.lock.json with an exact repository
commit and its SHA-256: anything else is refused, and a file whose content
does not match its SHA-256 is deleted and reported. See SOURCE.md.
"""
import hashlib
import json
import os

from huggingface_hub import hf_hub_download

CACHE_DIR = "./checkpoints"
_LOCK_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models.lock.json")
with open(_LOCK_PATH, encoding="utf-8") as _f:
    LOCK = json.load(_f)["models"]
_VERIFIED = os.path.join(CACHE_DIR, "verified.json")  # path -> [size, mtime_ns, sha256]


def _entry(repo_id, filename):
    for e in LOCK:
        if e["repo"] == repo_id and e["file"] == filename:
            return e
    raise RuntimeError(f"{repo_id}/{filename} is not listed in models.lock.json; refusing to download it.")


def _load_verified():
    try:
        with open(_VERIFIED, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _verify(path, entry):
    """Check the SHA-256 once; afterwards only re-check if size or date change."""
    st = os.stat(path)
    done = _load_verified()
    key = os.path.abspath(path)
    if done.get(key) == [st.st_size, st.st_mtime_ns, entry["sha256"]]:
        return
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    if h.hexdigest() != entry["sha256"]:
        os.remove(path)
        raise RuntimeError(f"{entry['repo']}/{entry['file']} does not match its SHA-256 in models.lock.json; "
                           "the file was deleted. Check your connection and try again.")
    done[key] = [st.st_size, st.st_mtime_ns, entry["sha256"]]
    with open(_VERIFIED, "w", encoding="utf-8") as f:
        json.dump(done, f, indent=1)


def pinned_download(repo_id, filename):
    e = _entry(repo_id, filename)
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = hf_hub_download(repo_id=repo_id, filename=filename, revision=e["revision"], cache_dir=CACHE_DIR)
    _verify(path, e)
    return path


def pinned_snapshot(repo_id):
    """Download every locked file of a repository; returns the local folder (for from_pretrained)."""
    paths = [pinned_download(repo_id, e["file"]) for e in LOCK if e["repo"] == repo_id]
    if not paths:
        raise RuntimeError(f"{repo_id} is not listed in models.lock.json; refusing to download it.")
    return os.path.dirname(paths[0])


def load_custom_model_from_hf(repo_id, model_filename="pytorch_model.bin", config_filename=None):
    model_path = pinned_download(repo_id, model_filename)
    if config_filename is None:
        return model_path
    return model_path, pinned_download(repo_id, config_filename)
