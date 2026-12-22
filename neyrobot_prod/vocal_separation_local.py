"""Local vocal separation (MDX-Net ONNX on CPU) for the lip-sync driver.

Suno rejects known songs ("matches an existing recording"), so the vocal stem
is now made on our own server: the open UVR MDX-Net vocal model (Kim_Vocal_2,
MIT-licensed UVR project) runs through onnxruntime. Free, no upload, no
provider, so no billing rules apply. The result is used ONLY to drive mouths;
the final clip keeps the original mix.

The model sees 44.1 kHz stereo as a 4 x 3072 x 256 spectrogram (real and
imaginary parts of both channels). Audio is cut into overlapping chunks,
each chunk goes through STFT -> model -> inverse STFT, and the trimmed chunk
centres are joined back together.
"""
from __future__ import annotations

import os
import subprocess
import threading
import time

import numpy as np

SAMPLE_RATE = 44100
HOP = 1024
DIM_T = 256
# UVR model data. Kim_Vocal_2 separates best but its activations need ~1.2 GB
# per pass; with the bot on a 2 GB server that is too close to an OOM kill.
# UVR_MDXNET_1_9703 peaks at ~640 MB, so it is the default.
PROFILES = {
    "UVR_MDXNET_1_9703.onnx": {"n_fft": 6144, "dim_f": 2048, "compensate": 1.035},
    "Kim_Vocal_2.onnx": {"n_fft": 7680, "dim_f": 3072, "compensate": 1.009},
}
DEFAULT_MODEL = "UVR_MDXNET_1_9703.onnx"
MODEL_PATH_ENV = "VOCAL_SEPARATION_MODEL"
DEFAULT_MODEL_PATH = f"/app/models/{DEFAULT_MODEL}"
MAX_SECONDS = 240
CHUNK = HOP * (DIM_T - 1)

_session = None
_session_lock = threading.Lock()
_windows: dict[int, np.ndarray] = {}


def profile(path: str | None = None) -> dict:
    return PROFILES.get(os.path.basename(path or model_path()), PROFILES[DEFAULT_MODEL])


def _window(n_fft: int) -> np.ndarray:
    if n_fft not in _windows:
        _windows[n_fft] = np.hanning(n_fft + 1)[:-1].astype(np.float32)  # periodic Hann, as torch.hann_window
    return _windows[n_fft]


def model_path() -> str:
    return os.environ.get(MODEL_PATH_ENV, "").strip() or DEFAULT_MODEL_PATH


def available() -> bool:
    if not os.path.isfile(model_path()):
        return False
    try:
        import onnxruntime  # noqa: F401
    except ImportError:
        return False
    return True


def _get_session():
    global _session
    with _session_lock:
        if _session is None:
            import onnxruntime as ort
            options = ort.SessionOptions()
            options.intra_op_num_threads = max(1, min(2, os.cpu_count() or 1))
            options.inter_op_num_threads = 1
            # The default memory arena peaked at ~2.8 GB on a 61 s track; the server has 2 GB.
            options.enable_cpu_mem_arena = False
            options.enable_mem_pattern = False
            _session = ort.InferenceSession(model_path(), options, providers=["CPUExecutionProvider"])
        return _session


def _stft(chunk: np.ndarray, n_fft: int, dim_f: int) -> np.ndarray:
    """(2, CHUNK) -> (4, dim_f, DIM_T), matching torch.stft(center=True, reflect)."""
    padded = np.pad(chunk, ((0, 0), (n_fft // 2, n_fft // 2)), mode="reflect")
    idx = np.arange(DIM_T)[:, None] * HOP + np.arange(n_fft)[None, :]
    out = np.empty((4, dim_f, DIM_T), dtype=np.float32)
    window = _window(n_fft)
    for c in range(2):
        spec = np.fft.rfft(padded[c][idx] * window, axis=1)[:, :dim_f].T  # (dim_f, DIM_T)
        out[2 * c] = spec.real
        out[2 * c + 1] = spec.imag
    return out


def _istft(spec: np.ndarray, n_fft: int, dim_f: int) -> np.ndarray:
    """(4, dim_f, DIM_T) -> (2, CHUNK): zero the cut bins, overlap-add, normalise."""
    bins = n_fft // 2 + 1
    length = n_fft + HOP * (DIM_T - 1)
    window = _window(n_fft)
    norm = np.zeros(length, dtype=np.float64)
    for t in range(DIM_T):
        norm[t * HOP:t * HOP + n_fft] += window ** 2
    norm = np.maximum(norm, 1e-8)
    out = np.empty((2, CHUNK), dtype=np.float32)
    for c in range(2):
        full = np.zeros((bins, DIM_T), dtype=np.complex64)
        full[:dim_f] = spec[2 * c] + 1j * spec[2 * c + 1]
        frames = np.fft.irfft(full.T, n=n_fft, axis=1) * window  # (DIM_T, n_fft)
        signal = np.zeros(length, dtype=np.float64)
        for t in range(DIM_T):
            signal[t * HOP:t * HOP + n_fft] += frames[t]
        signal /= norm
        out[c] = signal[n_fft // 2:n_fft // 2 + CHUNK]
    return out


def separate_array(mix: np.ndarray, run_model=None, model_profile: dict | None = None) -> np.ndarray:
    """Stereo float32 (2, n) at 44.1 kHz -> vocal stem of the same shape."""
    prof = model_profile or profile()
    n_fft, dim_f = prof["n_fft"], prof["dim_f"]
    trim = n_fft // 2
    gen = CHUNK - 2 * trim
    if mix.ndim != 2 or mix.shape[0] != 2:
        raise ValueError("expected stereo (2, n) audio")
    if run_model is None:
        session = _get_session()
        name = session.get_inputs()[0].name

        def run_model(batch):
            return session.run(None, {name: batch})[0]

    n = mix.shape[1]
    pad = gen - n % gen
    padded = np.concatenate([np.zeros((2, trim), np.float32), mix.astype(np.float32),
                             np.zeros((2, pad + trim), np.float32)], axis=1)
    pieces = []
    for start in range(0, n + pad, gen):
        spec = _stft(padded[:, start:start + CHUNK], n_fft, dim_f)
        vocal_spec = run_model(spec[None])[0]
        pieces.append(_istft(vocal_spec, n_fft, dim_f)[:, trim:-trim])
    return (np.concatenate(pieces, axis=1)[:, :n] * prof["compensate"]).astype(np.float32)


def decode(audio_bytes: bytes, ffmpeg: str = "ffmpeg") -> np.ndarray:
    proc = subprocess.run(
        [ffmpeg, "-v", "error", "-i", "pipe:0", "-f", "f32le", "-ac", "2", "-ar", str(SAMPLE_RATE), "pipe:1"],
        input=audio_bytes, capture_output=True, check=True, timeout=120,
    )
    data = np.frombuffer(proc.stdout, dtype=np.float32)
    if data.size < 2 * SAMPLE_RATE // 10:
        raise ValueError("audio too short to separate")
    return data.reshape(-1, 2).T.copy()


def encode_mp3(stereo: np.ndarray, ffmpeg: str = "ffmpeg") -> bytes:
    raw = np.clip(stereo, -1.0, 1.0).T.astype(np.float32).tobytes()
    proc = subprocess.run(
        [ffmpeg, "-v", "error", "-f", "f32le", "-ac", "2", "-ar", str(SAMPLE_RATE), "-i", "pipe:0",
         "-codec:a", "libmp3lame", "-b:a", "192k", "-f", "mp3", "pipe:1"],
        input=raw, capture_output=True, check=True, timeout=120,
    )
    return proc.stdout


def separate_vocals(audio_bytes: bytes, *, ffmpeg: str = "ffmpeg", log=None) -> bytes:
    """Encoded audio in, encoded mp3 vocal stem (same length) out. Blocking: run in a thread."""
    started = time.monotonic()
    mix = decode(audio_bytes, ffmpeg)
    seconds = mix.shape[1] / SAMPLE_RATE
    if seconds > MAX_SECONDS:
        raise ValueError(f"audio too long to separate ({seconds:.0f} s)")
    vocals = separate_array(mix)
    out = encode_mp3(vocals, ffmpeg)
    if log:
        log.info("local vocal separation done seconds=%.1f took=%.1fs", seconds, time.monotonic() - started)
    return out


def main(argv=None) -> int:
    """`python -m neyrobot_prod.vocal_separation_local IN OUT [FFMPEG]`.

    The bot runs separation in this child process: the model's ~640 MB of
    activations are returned to the system when it exits, and an out-of-memory
    kill hits the child instead of the bot.
    """
    import sys
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) not in (2, 3):
        print("usage: vocal_separation_local IN OUT [FFMPEG]", file=sys.stderr)
        return 2
    with open(args[0], "rb") as fh:
        audio = fh.read()
    out = separate_vocals(audio, ffmpeg=args[2] if len(args) == 3 else "ffmpeg")
    tmp = args[1] + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(out)
    os.replace(tmp, args[1])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
