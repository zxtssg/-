"""Deterministic one-channel synthetic tone, calibrated against local background.

SNR is the RMS of the injected waveform divided by the RMS of the original
background in the selected channel, measured over the target's active window.
All levels and channel conditions for one clip share one peak scale before
16-bit encoding. Cases whose measured post-encoding SNR is inaccurate are
rejected rather than silently relabelled.
"""
from __future__ import annotations
import hashlib
import io
import wave
import numpy as np

RATE = 22050
LEVEL_DB = {'weak': -25.0, 'medium': -15.0, 'strong': -5.0}
CONDITIONS = ('none', 'left_055', 'right_055')
MAX_ENCODING_ERROR_DB = 1.0
VERSION = 'snr-target-v1'


class CalibrationError(ValueError):
    """Input cannot produce an honest, measurable controlled-SNR example."""


def _rms(value):
    value = np.asarray(value, dtype=np.float64)
    return float(np.sqrt(np.mean(value * value)))


def _validate(background, rate):
    x = np.asarray(background, dtype=np.float64)
    if x.ndim != 2 or x.shape[1] != 2 or not np.isfinite(x).all():
        raise ValueError('Background must contain finite stereo samples')
    if not isinstance(rate, int) or rate < 8000 or len(x) < 8 * rate:
        raise ValueError('Expected at least eight seconds and rate >= 8000')
    return x


def add_target(background, source, offset, level, *, rate=RATE):
    x = _validate(background, rate)
    if level not in LEVEL_DB:
        raise ValueError('Unknown SNR level: ' + str(level))
    # Deliberately omit the level from the seed: all levels for a clip use the
    # same channel, time and frequency, so only strength changes.
    seed = int.from_bytes(hashlib.sha256(f'{source}:{offset}:snr-target-v1'.encode()).digest()[:8], 'big')
    rng = np.random.default_rng(seed)
    start = float(rng.uniform(1, 5.7))
    duration = float(rng.uniform(.65, 1.5))
    end = start + duration
    hz = float(rng.uniform(350, 4500))
    channel = int(rng.integers(0, 2))
    t = np.arange(len(x), dtype=np.float64) / rate
    envelope = np.clip(np.minimum((t - start) / .08, (end - t) / .08), 0, 1)
    template = envelope * np.sin(2 * np.pi * hz * t)
    first = int(np.ceil(start * rate))
    last = min(len(x), int(np.ceil(end * rate)))
    if last <= first:
        raise CalibrationError('Empty target interval')
    noise_rms = _rms(x[first:last, channel])
    tone_rms = _rms(template[first:last])
    if noise_rms <= 1e-12 or tone_rms <= 1e-12:
        raise CalibrationError('Selected channel has near-silent background in target window')
    amplitude = noise_rms * (10.0 ** (LEVEL_DB[level] / 20.0)) / tone_rms
    injected = x.copy()
    injected[:, channel] += amplitude * template
    actual = 20.0 * np.log10(_rms((injected - x)[first:last, channel]) / noise_rms)
    truth = {'start': start, 'end': end, 'frequency_hz': hz,
             'channel': ('left', 'right')[channel], 'amplitude': float(amplitude),
             'level': level, 'target_snr_db': LEVEL_DB[level],
             'float_snr_db': float(actual), 'start_sample': first, 'end_sample': last,
             'background_window_rms': noise_rms}
    return injected, truth


def _encode_samples(samples, rate):
    if not np.isfinite(samples).all() or np.max(np.abs(samples)) > .981:
        raise CalibrationError('Input exceeds shared encoding headroom')
    pcm = (samples * 32767.0).astype('<i2')
    out = io.BytesIO()
    with wave.open(out, 'wb') as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(pcm.tobytes())
    return out.getvalue(), pcm


def build_examples(background, source, offset, *, rate=RATE):
    """Return natural and 3 calibrated tones x 3 conditions, plus measurements."""
    bg = _validate(background, rate)
    pairs = {level: add_target(bg, source, offset, level, rate=rate) for level in LEVEL_DB}
    peak = max(float(np.max(np.abs(value))) for value in [bg] + [item[0] for item in pairs.values()])
    if peak <= 1e-12:
        raise CalibrationError('Near-silent clip')
    # A common scale preserves relative SNR and gives quiet float recordings
    # enough 16-bit precision. It also prevents clipping for every level.
    scale = .95 / peak
    rows = []
    for condition in CONDITIONS:
        gains = np.ones(2)
        if condition == 'left_055': gains[0] = .55
        if condition == 'right_055': gains[1] = .55
        reference = bg * scale * gains
        natural_raw, natural_pcm = _encode_samples(reference, rate)
        rows.append({'kind': 'natural', 'condition': condition, 'truth': None,
                     'raw': natural_raw, 'shared_peak_scale': scale})
        for level, (signal, label) in pairs.items():
            raw, pcm = _encode_samples(signal * scale * gains, rate)
            channel = 0 if label['channel'] == 'left' else 1
            window = slice(label['start_sample'], label['end_sample'])
            noise = natural_pcm[window, channel].astype(np.float64)
            # Separate quantization of the identically scaled reference lets us
            # measure the injected signal after the actual encoding operation.
            added = pcm[window, channel].astype(np.float64) - noise
            nrms, srms = _rms(noise), _rms(added)
            if nrms == 0 or srms == 0:
                raise CalibrationError('SNR unmeasurable after PCM16 encoding')
            measured = float(20 * np.log10(srms / nrms))
            error = abs(measured - label['target_snr_db'])
            if not np.isfinite(measured) or error > MAX_ENCODING_ERROR_DB:
                raise CalibrationError('PCM16 SNR error exceeds tolerance: %.3f dB' % error)
            truth = {**label, 'pcm16_snr_db': measured, 'pcm16_error_db': float(error)}
            rows.append({'kind': level, 'condition': condition, 'truth': truth,
                         'raw': raw, 'shared_peak_scale': scale})
    return rows
