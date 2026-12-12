"""Explainable stereo narrow-band anomaly locator (heuristic, not speech separation)."""
from __future__ import annotations

import io
import wave

import numpy as np
from scipy import ndimage, signal

VERSION = 'stereo-locator-v1'


def locate(raw: bytes, *, limit: int = 3, use_channel_difference: bool = True) -> dict:
    """Locate persistent, locally prominent, channel-imbalanced spectral regions.

    Times are relative to the original WAV, and scores are ranking scores rather
    than calibrated probabilities. Input is limited to a stereo 16-bit PCM WAV.
    """
    limit = max(0, min(int(limit), 3))
    with wave.open(io.BytesIO(raw), 'rb') as wav:
        rate, frames = wav.getframerate(), wav.getnframes()
        if wav.getnchannels() != 2 or wav.getsampwidth() != 2 or wav.getcomptype() != 'NONE':
            raise ValueError('定位器需要双声道 16 位 PCM WAV')
        if not 8000 <= rate <= 96000 or not 0.5 <= frames / rate <= 60:
            raise ValueError('录音采样率或时长不在支持范围内')
        samples = np.frombuffer(wav.readframes(frames), dtype='<i2').reshape(-1, 2).astype(np.float64) / 32768
    n = min(2048, len(samples))
    freq, times, z = signal.stft(samples.T, rate, nperseg=n, noverlap=n // 2, boundary=None, axis=-1)
    magnitude = np.abs(z)
    amplitude = np.max(magnitude, axis=0)
    difference = np.abs(magnitude[0] - magnitude[1]) / (magnitude[0] + magnitude[1] + 1e-9)
    background = ndimage.median_filter(amplitude, size=(31, 1), mode='nearest')
    prominence = 20 * np.log10((amplitude + 1e-8) / (background + 1e-8))
    floor = max(float(np.median(amplitude)) * 3.0, 1e-5)
    active = ((freq[:, None] >= 150) & (freq[:, None] <= min(5000, rate / 2)) &
              (amplitude > floor) & (prominence >= 8.0))
    if use_channel_difference:
        active &= difference >= 0.30
    # Consecutive evidence: at least 4 of 5 neighbouring frames, no hardcoded time/frequency.
    support = ndimage.uniform_filter1d(active.astype(float), size=5, axis=1, mode='constant')
    active &= support >= 0.8
    labels, count = ndimage.label(active, structure=np.ones((3, 3)))
    candidates = []
    hop_seconds = (n // 2) / rate
    for component in range(1, count + 1):
        fi, ti = np.where(labels == component)
        if len(np.unique(ti)) < 4:
            continue
        weight = amplitude[fi, ti]
        total = float(weight.sum())
        if not total:
            continue
        peak_index = int(np.argmax(weight))
        peak_frequency = float(freq[fi[peak_index]])
        channel = 'left' if float(magnitude[0, fi, ti].sum()) > float(magnitude[1, fi, ti].sum()) else 'right'
        p = float(np.average(prominence[fi, ti], weights=weight))
        d = float(np.average(difference[fi, ti], weights=weight))
        persistence = min(1.0, len(np.unique(ti)) / 12.0)
        score = ((p / (p + 30.0)) * 0.45 + (d * 0.35 if use_channel_difference else 0) + persistence * 0.20)
        if not use_channel_difference:
            score /= 0.65
        candidates.append({'start': round(max(0.0, float(times[ti.min()] - n / rate / 2)), 3),
                           'end': round(min(frames / rate, float(times[ti.max()] + n / rate / 2)), 3),
                           'frequency_hz': round(peak_frequency, 1), 'channel': channel,
                           'score': round(score, 3), 'prominence_db': round(p, 1),
                           'channel_difference': round(d, 3), 'support_frames': int(len(np.unique(ti)))})
    candidates.sort(key=lambda item: item['score'], reverse=True)
    # Neighbouring frequency bins of one event must not occupy every result slot.
    selected = []
    for item in candidates if limit else []:
        if any(item['channel'] == prior['channel'] and abs(item['frequency_hz'] - prior['frequency_hz']) < 100 and
               item['start'] < prior['end'] and prior['start'] < item['end'] for prior in selected):
            continue
        selected.append(item)
        if len(selected) >= limit:
            break
    return {'version': VERSION, 'duration': round(frames / rate, 3), 'candidates': selected,
            'limitations': '仅定位声道差异明显且持续的窄带异常；分数不是概率，也不代表结论。'}
