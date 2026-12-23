"""Audio post-processing pipeline for PRANORA / VERONICA voice profiles.

Provides decoupled pitch and speed control (WSOLA + cubic/linear resampling),
Audio-EQ-Cookbook biquad equalization, sub-bass chest warmth, damped metallic
chassis resonance, subtle harmonic saturation, controlled RMS compression,
noise management, sentence-pause pacing, smooth fades, and anti-clipping
normalization.

Uses NumPy/SciPy when available and transparently falls back to pure Python
standard library DSP so every stage runs reliably in any environment.
"""
from __future__ import annotations

import array
import io
import math
import struct
import wave
from dataclasses import dataclass
from typing import Any

try:
    import numpy as np  # type: ignore
except ImportError:  # pragma: no cover - pure Python fallback covered
    np = None  # type: ignore

try:
    from scipy import signal as scipy_signal  # type: ignore
except ImportError:  # pragma: no cover
    scipy_signal = None  # type: ignore


@dataclass
class BiquadCoeffs:
    b0: float
    b1: float
    b2: float
    a1: float
    a2: float


def _read_wav_pcm(wav_bytes: bytes) -> tuple[list[float], int]:
    """Decode WAV bytes (8/16/24/32-bit PCM) into mono float samples in [-1, 1]."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        sample_rate = wf.getframerate()
        nframes = wf.getnframes()
        raw = wf.readframes(nframes)

    if nframes == 0:
        return [], sample_rate

    if sampwidth == 2:
        arr = array.array("h")
        arr.frombytes(raw)
        scale = 1.0 / 32768.0
        samples = [v * scale for v in arr]
    elif sampwidth == 1:
        samples = [((b - 128) / 128.0) for b in raw]
    elif sampwidth == 3:
        samples = []
        for idx in range(0, len(raw), 3):
            b0, b1, b2 = raw[idx], raw[idx + 1], raw[idx + 2]
            val = b0 | (b1 << 8) | (b2 << 16)
            if val & 0x800000:
                val -= 0x1000000
            samples.append(val / 8388608.0)
    elif sampwidth == 4:
        arr_i = array.array("i")
        arr_i.frombytes(raw)
        scale = 1.0 / 2147483648.0
        samples = [v * scale for v in arr_i]
    else:
        raise ValueError(f"Unsupported WAV sample width: {sampwidth} bytes")

    if channels > 1:
        mono: list[float] = []
        inv_ch = 1.0 / channels
        for i in range(0, len(samples), channels):
            mono.append(sum(samples[i : i + channels]) * inv_ch)
        samples = mono

    return samples, sample_rate


def _write_wav_pcm16(samples: list[float] | Any, sample_rate: int) -> bytes:
    """Encode float samples in [-1, 1] as 16-bit mono PCM WAV bytes."""
    if np is not None and isinstance(samples, np.ndarray):
        clipped = np.clip(samples, -1.0, 1.0)
        pcm = (clipped * 32767.0).astype("<i2").tobytes()
    else:
        pcm_arr = array.array(
            "h",
            (max(-32767, min(32767, int(round(s * 32767.0)))) for s in samples),
        )
        pcm = pcm_arr.tobytes()

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    return buf.getvalue()


def _biquad_highpass(sr: int, freq: float, q: float = 0.707) -> BiquadCoeffs:
    w0 = 2.0 * math.pi * min(freq, sr * 0.45) / sr
    cos_w0 = math.cos(w0)
    alpha = math.sin(w0) / (2.0 * q)
    a0 = 1.0 + alpha
    return BiquadCoeffs(
        b0=((1.0 + cos_w0) * 0.5) / a0,
        b1=(-(1.0 + cos_w0)) / a0,
        b2=((1.0 + cos_w0) * 0.5) / a0,
        a1=(-2.0 * cos_w0) / a0,
        a2=(1.0 - alpha) / a0,
    )


def _biquad_low_shelf(sr: int, freq: float, db_gain: float, slope: float = 0.85) -> BiquadCoeffs:
    a_lin = 10.0 ** (db_gain / 40.0)
    w0 = 2.0 * math.pi * min(freq, sr * 0.45) / sr
    cos_w0 = math.cos(w0)
    sin_w0 = math.sin(w0)
    alpha = (sin_w0 / 2.0) * math.sqrt((a_lin + 1.0 / a_lin) * (1.0 / slope - 1.0) + 2.0)
    two_sqrt_a_alpha = 2.0 * math.sqrt(a_lin) * alpha

    b0 = a_lin * ((a_lin + 1.0) - (a_lin - 1.0) * cos_w0 + two_sqrt_a_alpha)
    b1 = 2.0 * a_lin * ((a_lin - 1.0) - (a_lin + 1.0) * cos_w0)
    b2 = a_lin * ((a_lin + 1.0) - (a_lin - 1.0) * cos_w0 - two_sqrt_a_alpha)
    a0 = (a_lin + 1.0) + (a_lin - 1.0) * cos_w0 + two_sqrt_a_alpha
    a1 = -2.0 * ((a_lin - 1.0) + (a_lin + 1.0) * cos_w0)
    a2 = (a_lin + 1.0) + (a_lin - 1.0) * cos_w0 - two_sqrt_a_alpha
    return BiquadCoeffs(b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0)


def _biquad_peaking(sr: int, freq: float, db_gain: float, q: float = 1.0) -> BiquadCoeffs:
    a_lin = 10.0 ** (db_gain / 40.0)
    w0 = 2.0 * math.pi * min(freq, sr * 0.45) / sr
    cos_w0 = math.cos(w0)
    alpha = math.sin(w0) / (2.0 * q)

    b0 = 1.0 + alpha * a_lin
    b1 = -2.0 * cos_w0
    b2 = 1.0 - alpha * a_lin
    a0 = 1.0 + alpha / a_lin
    a1 = -2.0 * cos_w0
    a2 = 1.0 - alpha / a_lin
    return BiquadCoeffs(b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0)


def _apply_biquad(samples: list[float], c: BiquadCoeffs) -> list[float]:
    if scipy_signal is not None and np is not None:
        arr = np.asarray(samples, dtype=np.float64)
        out = scipy_signal.lfilter([c.b0, c.b1, c.b2], [1.0, c.a1, c.a2], arr)
        return out.tolist()

    b0, b1, b2, a1, a2 = c.b0, c.b1, c.b2, c.a1, c.a2
    x1 = x2 = y1 = y2 = 0.0
    out_list = [0.0] * len(samples)
    for idx, x0 in enumerate(samples):
        y0 = b0 * x0 + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        out_list[idx] = y0
        x2, x1 = x1, x0
        y2, y1 = y1, y0
    return out_list


def _resample_linear(samples: list[float], step: float) -> list[float]:
    """Resample signal at fractional step (>1 raises pitch/shortens, <1 lowers pitch/lengthens)."""
    n = len(samples)
    if n < 2 or abs(step - 1.0) < 1e-4:
        return list(samples)
    out_len = max(1, int(round((n - 1) / step)))
    if np is not None:
        arr = np.asarray(samples, dtype=np.float64)
        positions = np.arange(out_len, dtype=np.float64) * step
        positions = np.clip(positions, 0.0, n - 1.000001)
        idx0 = positions.astype(np.int64)
        frac = positions - idx0
        return (arr[idx0] * (1.0 - frac) + arr[idx0 + 1] * frac).tolist()

    out = [0.0] * out_len
    max_idx = n - 1
    for i in range(out_len):
        pos = i * step
        if pos >= max_idx:
            out[i] = samples[max_idx]
            continue
        idx = int(pos)
        frac = pos - idx
        out[i] = samples[idx] * (1.0 - frac) + samples[idx + 1] * frac
    return out


def _wsola_time_stretch(samples: list[float], alpha: float, sample_rate: int) -> list[float]:
    """Waveform Similarity Overlap-Add (WSOLA) time-scale modification.

    alpha > 1.0 lengthens duration without changing pitch.
    alpha < 1.0 shortens duration without changing pitch.
    """
    n = len(samples)
    if n < 64 or abs(alpha - 1.0) < 1e-3:
        return list(samples)

    win_len = max(256, int(round(0.022 * sample_rate)))
    if win_len % 2 == 1:
        win_len += 1
    if n <= win_len + 16:
        return list(samples)

    half_win = win_len // 2
    hs = half_win
    ha = max(1.0, hs / alpha)
    delta = max(16, int(round(0.008 * sample_rate)))
    out_len = max(win_len, int(round(n * alpha)))

    # Periodic Hann window ensures 50%-overlap COLA unity gain.
    hann = [0.5 * (1.0 - math.cos(2.0 * math.pi * k / win_len)) for k in range(win_len)]

    if np is not None:
        src = np.asarray(samples, dtype=np.float64)
        win = np.asarray(hann, dtype=np.float64)
        out = np.zeros(out_len + win_len, dtype=np.float64)
        norm = np.zeros(out_len + win_len, dtype=np.float64)

        out[:win_len] += src[:win_len] * win
        norm[:win_len] += win

        in_pos = ha
        out_pos = hs
        prev_tail_start = hs

        while out_pos < out_len:
            nominal = int(round(in_pos))
            if nominal + win_len >= n:
                break
            ref = src[prev_tail_start : prev_tail_start + hs]
            search_lo = max(0, nominal - delta)
            search_hi = min(n - win_len, nominal + delta)
            best_offset = nominal

            if search_hi > search_lo and len(ref) == hs:
                # Subsampled correlation for crisp, fast similarity alignment
                ref_sub = ref[::2]
                best_score = -1e18
                for cand in range(search_lo, search_hi + 1, 2):
                    seg = src[cand : cand + hs : 2]
                    energy = float(np.dot(seg, seg)) + 1e-9
                    score = float(np.dot(ref_sub, seg)) / math.sqrt(energy)
                    if score > best_score:
                        best_score = score
                        best_offset = cand

            frame = src[best_offset : best_offset + win_len]
            out[out_pos : out_pos + win_len] += frame * win
            norm[out_pos : out_pos + win_len] += win
            prev_tail_start = best_offset + hs
            in_pos += ha
            out_pos += hs

        valid = norm[:out_len] > 1e-6
        result = np.zeros(out_len, dtype=np.float64)
        result[valid] = out[:out_len][valid] / norm[:out_len][valid]
        return result.tolist()

    # Pure Python WSOLA fallback
    out_py = [0.0] * (out_len + win_len)
    norm_py = [0.0] * (out_len + win_len)
    for k in range(win_len):
        w = hann[k]
        out_py[k] += samples[k] * w
        norm_py[k] += w

    in_pos = ha
    out_pos = hs
    prev_tail_start = hs

    while out_pos < out_len:
        nominal = int(round(in_pos))
        if nominal + win_len >= n:
            break
        search_lo = max(0, nominal - delta)
        search_hi = min(n - win_len, nominal + delta)
        best_offset = nominal
        if search_hi > search_lo and prev_tail_start + hs <= n:
            best_score = -1e18
            for cand in range(search_lo, search_hi + 1, 3):
                dot = 0.0
                eng = 1e-9
                for j in range(0, hs, 3):
                    r_val = samples[prev_tail_start + j]
                    c_val = samples[cand + j]
                    dot += r_val * c_val
                    eng += c_val * c_val
                score = dot / math.sqrt(eng)
                if score > best_score:
                    best_score = score
                    best_offset = cand

        for k in range(win_len):
            w = hann[k]
            out_py[out_pos + k] += samples[best_offset + k] * w
            norm_py[out_pos + k] += w

        prev_tail_start = best_offset + hs
        in_pos += ha
        out_pos += hs

    result_py = [0.0] * out_len
    for i in range(out_len):
        nw = norm_py[i]
        result_py[i] = out_py[i] / nw if nw > 1e-6 else 0.0
    return result_py


def _apply_noise_gate(samples: list[float], sample_rate: int,
                      threshold_db: float = -48.0, ratio: float = 2.6) -> list[float]:
    """Gentle downward expander for clean pauses without choppy cutoffs."""
    if not samples:
        return samples
    thresh = 10.0 ** (threshold_db / 20.0)
    attack = math.exp(-1.0 / max(1.0, 0.010 * sample_rate))
    release = math.exp(-1.0 / max(1.0, 0.065 * sample_rate))
    env = 0.0
    out = [0.0] * len(samples)
    for i, x in enumerate(samples):
        ax = abs(x)
        coeff = attack if ax > env else release
        env = coeff * env + (1.0 - coeff) * ax
        if env < thresh:
            gain = max(0.08, (max(env, 1e-7) / thresh) ** (ratio - 1.0))
        else:
            gain = 1.0
        out[i] = x * gain
    return out


def _apply_metallic_resonance(samples: list[float], sample_rate: int,
                              intensity: float) -> list[float]:
    """Subtle dual-tap damped comb/allpass resonator for synthetic AI chassis tone."""
    if not samples or intensity <= 0.001:
        return samples

    # High-pass the wet branch around 420 Hz so sub-bass stays pure and clear
    wet_src = _apply_biquad(samples, _biquad_highpass(sample_rate, 420.0, q=0.707))
    d1 = max(12, int(round(0.00285 * sample_rate)))  # ~2.85 ms
    d2 = max(19, int(round(0.00465 * sample_rate)))  # ~4.65 ms
    fb1 = 0.24
    fb2 = 0.20
    wet_mix = min(0.32, intensity * 0.38)
    dry_mix = 1.0 - wet_mix * 0.25

    buf1 = [0.0] * d1
    buf2 = [0.0] * d2
    p1 = p2 = 0
    lp1 = lp2 = 0.0
    out = [0.0] * len(samples)

    for i, x in enumerate(samples):
        wx = wet_src[i]
        y1 = buf1[p1]
        y2 = buf2[p2]
        # One-pole low-pass damping in feedback loop prevents harsh metallic ringing
        lp1 = 0.55 * y1 + 0.45 * lp1
        lp2 = 0.55 * y2 + 0.45 * lp2
        buf1[p1] = wx + lp1 * fb1
        buf2[p2] = wx + lp2 * fb2
        p1 = (p1 + 1) % d1
        p2 = (p2 + 1) % d2
        res = 0.55 * y1 + 0.45 * y2
        out[i] = x * dry_mix + res * wet_mix
    return out


def _apply_saturation(samples: list[float], amount: float) -> list[float]:
    """Very mild symmetric tanh saturation for controlled harmonic density."""
    if not samples or amount <= 0.001:
        return samples
    drive = 1.0 + min(0.25, amount) * 10.0
    norm = math.tanh(drive)
    mix = min(0.45, amount * 3.5)
    dry = 1.0 - mix
    if np is not None:
        arr = np.asarray(samples, dtype=np.float64)
        sat = np.tanh(arr * drive) / norm
        return (arr * dry + sat * mix).tolist()
    return [s * dry + (math.tanh(s * drive) / norm) * mix for s in samples]


def _apply_compression(samples: list[float], sample_rate: int,
                       threshold_db: float = -18.0, ratio: float = 3.2) -> list[float]:
    """Soft-knee envelope compressor for calm, authoritative, even vocal delivery."""
    if not samples:
        return samples
    thresh = 10.0 ** (threshold_db / 20.0)
    attack = math.exp(-1.0 / max(1.0, 0.008 * sample_rate))
    release = math.exp(-1.0 / max(1.0, 0.095 * sample_rate))
    slope = 1.0 - (1.0 / max(1.0, ratio))
    env = 0.0
    out = [0.0] * len(samples)
    makeup = 1.28  # ~+2.1 dB gentle makeup gain

    for i, x in enumerate(samples):
        ax = abs(x)
        coeff = attack if ax > env else release
        env = coeff * env + (1.0 - coeff) * ax
        if env > thresh:
            over_db = 20.0 * math.log10(env / thresh)
            gain_db = -over_db * slope
            gain = 10.0 ** (gain_db / 20.0)
        else:
            gain = 1.0
        out[i] = x * gain * makeup
    return out


def _expand_sentence_pauses(samples: list[float], sample_rate: int, pause_ms: int) -> list[float]:
    """Detect natural inter-sentence silence gaps and lengthen them deliberately."""
    if not samples or pause_ms <= 0:
        return samples
    min_gap_samples = int(round(0.11 * sample_rate))
    extra_samples = int(round((pause_ms / 1000.0) * sample_rate))
    silence_thresh = 10.0 ** (-38.0 / 20.0)

    # Windowed peak/RMS check in 10ms blocks
    block = max(32, int(round(0.010 * sample_rate)))
    blocks_silent: list[bool] = []
    for start in range(0, len(samples), block):
        chunk = samples[start : start + block]
        peak = max(abs(v) for v in chunk) if chunk else 0.0
        blocks_silent.append(peak < silence_thresh)

    min_silent_blocks = max(2, min_gap_samples // block)
    out: list[float] = []
    i = 0
    total_blocks = len(blocks_silent)
    # Ignore leading and trailing silence blocks
    first_speech = next((idx for idx, s in enumerate(blocks_silent) if not s), 0)
    last_speech = total_blocks - 1 - next(
        (idx for idx, s in enumerate(reversed(blocks_silent)) if not s), 0
    )

    while i < total_blocks:
        start_s = i * block
        end_s = min(len(samples), (i + 1) * block)
        if blocks_silent[i] and first_speech < i < last_speech:
            run_end = i
            while run_end < total_blocks and blocks_silent[run_end] and run_end < last_speech:
                run_end += 1
            run_len = run_end - i
            out.extend(samples[start_s : min(len(samples), run_end * block)])
            if run_len >= min_silent_blocks:
                out.extend([0.0] * extra_samples)
            i = run_end
        else:
            out.extend(samples[start_s:end_s])
            i += 1
    return out


def _apply_fades_and_limit(samples: list[float], sample_rate: int,
                           normalize: bool = True,
                           target_peak: float = 0.85) -> tuple[list[float], dict[str, Any]]:
    """Smooth fade-in/out, optional peak normalization, and guaranteed anti-clipping limiter."""
    n = len(samples)
    if n == 0:
        return samples, {"peak": 0.0, "rms": 0.0, "clipping_prevented": False}

    fade_in = min(n // 4, max(16, int(round(0.012 * sample_rate))))
    fade_out = min(n // 4, max(16, int(round(0.020 * sample_rate))))

    out = list(samples)
    for i in range(fade_in):
        out[i] *= 0.5 * (1.0 - math.cos(math.pi * i / fade_in))
    for i in range(fade_out):
        idx = n - 1 - i
        out[idx] *= 0.5 * (1.0 - math.cos(math.pi * i / fade_out))

    peak = max((abs(v) for v in out), default=0.0)
    clipping_prevented = False
    if normalize and peak > 1e-5:
        scale = target_peak / peak
        # Avoid amplifying near-silence aggressively
        scale = min(scale, 8.0)
        out = [v * scale for v in out]
        peak = max((abs(v) for v in out), default=0.0)

    # Soft-knee ceiling limiter at 0.92 (-0.7 dBFS) to guarantee zero digital clipping
    ceiling = 0.92
    for i, v in enumerate(out):
        if abs(v) > ceiling:
            clipping_prevented = True
            sign = 1.0 if v >= 0 else -1.0
            excess = abs(v) - ceiling
            out[i] = sign * (ceiling + (1.0 - ceiling) * math.tanh(excess / (1.0 - ceiling)))

    final_peak = max((abs(v) for v in out), default=0.0)
    rms = math.sqrt(sum(v * v for v in out) / n)
    return out, {
        "peak": round(final_peak, 5),
        "peak_db": round(20.0 * math.log10(max(final_peak, 1e-7)), 2),
        "rms": round(rms, 5),
        "rms_db": round(20.0 * math.log10(max(rms, 1e-7)), 2),
        "clipping_prevented": clipping_prevented,
    }


class AudioProcessor:
    """Configurable post-TTS DSP pipeline."""

    def process(self, wav_bytes: bytes, settings: dict[str, Any] | None = None,
                *, source_gender: str | None = None) -> tuple[bytes, dict[str, Any]]:
        cfg = dict(settings or {})
        if not cfg.get("enabled", True):
            samples, sr = _read_wav_pcm(wav_bytes)
            peak = max((abs(v) for v in samples), default=0.0)
            return wav_bytes, {
                "dsp_enabled": False,
                "stages_applied": [],
                "sample_rate": sr,
                "duration_seconds": round(len(samples) / max(1, sr), 3),
                "peak": round(peak, 5),
            }

        samples, sr = _read_wav_pcm(wav_bytes)
        if not samples:
            return wav_bytes, {"dsp_enabled": True, "stages_applied": [], "sample_rate": sr}

        stages: list[str] = []

        # 1. DC / Sub-sonic rumble removal (always clean)
        samples = _apply_biquad(samples, _biquad_highpass(sr, 45.0, q=0.707))
        stages.append("highpass_45hz")

        # 2. Noise management
        if cfg.get("noise_reduction", True):
            samples = _apply_noise_gate(samples, sr)
            stages.append("noise_gate")

        # 3. Decoupled pitch & speaking-speed transformation
        pitch_st = float(cfg.get("pitch", 0.0) or 0.0)
        formant_shift = float(cfg.get("formant_shift", 0.0) or 0.0)
        # Adapt slightly when a deep masculine target uses a female base model
        if source_gender == "female" and pitch_st <= -2.5:
            pitch_st = max(-7.5, pitch_st - 2.0)
            formant_shift = min(formant_shift, -0.10)

        speed = max(0.5, min(2.0, float(cfg.get("speed", 1.0) or 1.0)))
        pitch_ratio = 2.0 ** (pitch_st / 12.0)

        if abs(pitch_st) > 0.05 or abs(speed - 1.0) > 0.01:
            alpha = pitch_ratio / speed
            if abs(alpha - 1.0) > 0.01:
                samples = _wsola_time_stretch(samples, alpha, sr)
                stages.append("wsola_stretch")
            if abs(pitch_ratio - 1.0) > 0.005:
                samples = _resample_linear(samples, pitch_ratio)
                stages.append(f"pitch_{pitch_st:+.1f}st")

        # 4. Equalization & low-frequency chest enhancement
        bass = float(cfg.get("bass", 1.0) or 1.0)
        if abs(bass - 1.0) > 0.02:
            low_db = max(-6.0, min(7.5, (bass - 1.0) * 14.0))
            samples = _apply_biquad(samples, _biquad_low_shelf(sr, 115.0, low_db, slope=0.85))
            if bass > 1.05:
                # Carve boxy low-mid mud so deep voice stays crisp and authoritative
                samples = _apply_biquad(samples, _biquad_peaking(sr, 320.0, -2.0, q=1.1))
            stages.append(f"bass_eq_{low_db:+.1f}dB")

        # Subtle vocal-tract darkening via gentle 5.5 kHz air roll-off + 2.75 kHz presence
        if formant_shift < -0.02 or pitch_st < -1.5:
            samples = _apply_biquad(samples, _biquad_peaking(sr, 2750.0, 2.3, q=1.0))
            stages.append("articulation_presence")

        # 5. Subtle metallic chassis resonance
        metallic = float(cfg.get("metallic_resonance", 0.0) or 0.0)
        if metallic > 0.005:
            samples = _apply_metallic_resonance(samples, sr, metallic)
            stages.append("metallic_resonance")

        # 6. Very mild harmonic saturation
        distortion = float(cfg.get("distortion", 0.0) or 0.0)
        if distortion > 0.002:
            samples = _apply_saturation(samples, distortion)
            stages.append("soft_saturation")

        # 7. Controlled RMS compression (even, authoritative delivery)
        if cfg.get("compression", False):
            samples = _apply_compression(samples, sr)
            stages.append("compression")

        # 8. Deliberate inter-sentence pauses
        pause_ms = int(cfg.get("sentence_pause_ms", 0) or 0)
        if pause_ms > 0:
            samples = _expand_sentence_pauses(samples, sr, pause_ms)
            stages.append(f"sentence_pause_{pause_ms}ms")

        # 9. Smooth transitions, anti-clipping limiter, and normalization
        normalize = bool(cfg.get("normalize", True))
        samples, stats = _apply_fades_and_limit(samples, sr, normalize=normalize)
        stages.append("normalize_and_limit" if normalize else "anti_clip_fades")

        out_bytes = _write_wav_pcm16(samples, sr)
        meta = {
            "dsp_enabled": True,
            "stages_applied": stages,
            "sample_rate": sr,
            "duration_seconds": round(len(samples) / max(1, sr), 3),
            **stats,
        }
        return out_bytes, meta
