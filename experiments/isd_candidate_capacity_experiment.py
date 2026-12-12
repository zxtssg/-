"""Expanded/adaptive internal candidate extraction, separate from frozen v1/v2.

The result is an internal pool rather than a user-facing list. It may contain
up to 48 items; a separate trained ranker still emits at most three alerts.
"""
from __future__ import annotations
import io
import wave
import numpy as np
from scipy import ndimage, signal
from stereo_locator_v2_fusion import same_event

VERSION = 'stereo-candidate-adaptive-v1'
MAX_PER_CHANNEL_VARIANT = 48
DEFAULT_PER_CHANNEL_VARIANT = 12


def read_audio(raw):
    with wave.open(io.BytesIO(raw), 'rb') as wav:
        rate, frames = wav.getframerate(), wav.getnframes()
        if wav.getnchannels() != 2 or wav.getsampwidth() != 2 or wav.getcomptype() != 'NONE':
            raise ValueError('定位器需要双声道 16 位 PCM WAV')
        if not 8000 <= rate <= 96000 or not .5 <= frames / rate <= 60:
            raise ValueError('录音采样率或时长不在支持范围内')
        data = wav.readframes(frames)
    if len(data) != frames * 4:
        raise ValueError('录音数据不完整')
    return np.frombuffer(data, dtype='<i2').reshape(-1, 2).astype(np.float64) / 32768, rate


def equalize(audio, rate):
    """Match v2's gain adjustment and PCM16 round trip."""
    frame = max(1, rate // 10)
    usable = (len(audio) // frame) * frame
    blocks = audio[:usable].reshape(-1, frame, 2)
    rms = np.sqrt(np.mean(blocks * blocks, axis=1))
    valid = (rms[:, 0] > 1e-4) & (rms[:, 1] > 1e-4)
    ratio = float(np.median(np.log((rms[valid, 0] + 1e-12) / (rms[valid, 1] + 1e-12)))) if valid.any() else 0.0
    db = float(np.clip(20 * ratio / np.log(10), -6, 6))
    factors = [1., 1.]
    if abs(db) >= 2.0:
        factors[0 if db > 0 else 1] = 10 ** (-abs(db) / 20)
    adjusted = (np.clip(audio * np.asarray(factors), -1, 1) * 32767).astype('<i2').astype(np.float64) / 32768
    return adjusted, {'estimated_left_over_right_db': round(db, 2),
                      'left_factor': round(factors[0], 4), 'right_factor': round(factors[1], 4),
                      'valid_frames': int(valid.sum())}


def detect(audio, rate, *, profile='adaptive', limit=DEFAULT_PER_CHANNEL_VARIANT):
    if profile not in ('expanded', 'adaptive', 'sensitive'):
        raise ValueError('Unknown candidate profile')
    limit = max(0, min(int(limit), MAX_PER_CHANNEL_VARIANT))
    if not limit:
        return []
    n = min(2048, len(audio))
    freq, times, spectrum = signal.stft(audio.T, rate, nperseg=n, noverlap=n//2, boundary=None, axis=-1)
    magnitude = np.abs(spectrum)
    amplitude = np.max(magnitude, axis=0)
    difference = np.abs(magnitude[0] - magnitude[1]) / (magnitude[0] + magnitude[1] + 1e-9)
    background = ndimage.median_filter(amplitude, size=(31, 1), mode='nearest')
    prominence = 20 * np.log10((amplitude + 1e-8) / (background + 1e-8))
    band = (freq >= 150) & (freq <= min(5000, rate/2))
    median_level = float(np.median(amplitude))
    if profile == 'expanded':
        floor = max(median_level * 3.0, 1e-5)
        active = band[:, None] & (amplitude > floor) & (prominence >= 8.0) & (difference >= .30)
    else:
        # Contrast threshold follows each frame's spectral variability; the
        # frequency-local median remains the reference for every time bin.
        inband = prominence[band]
        center = np.median(inband, axis=0)
        mad = np.median(np.abs(inband - center), axis=0)
        if profile == 'adaptive':
            contrast = np.clip(5.5 + .5 * mad, 6.0, 8.0)
            floor, channel_cutoff = max(median_level * 1.8, 1e-5), .22
        else:
            contrast = np.clip(3.5 + .5 * mad, 4.5, 6.5)
            floor, channel_cutoff = max(median_level * 1.3, 1e-5), .15
        active = band[:, None] & (amplitude > floor) & (prominence >= contrast[None, :]) & (difference >= channel_cutoff)
    support = ndimage.uniform_filter1d(active.astype(float), size=5, axis=1, mode='constant')
    active &= support >= (.4 if profile == 'sensitive' else .8)
    labels, count = ndimage.label(active, structure=np.ones((3, 3)))
    time_background = np.median(amplitude, axis=1)
    found = []
    # Process each component inside its bounding rectangle instead of scanning
    # the entire spectrogram once per component. This is equivalent to
    # np.where(labels == component) but keeps permissive profiles tractable.
    for component, bounds in enumerate(ndimage.find_objects(labels, max_label=count), start=1):
        if bounds is None:
            continue
        fi, ti = np.nonzero(labels[bounds] == component)
        fi = fi + bounds[0].start
        ti = ti + bounds[1].start
        if len(np.unique(ti)) < (2 if profile == 'sensitive' else 4):
            continue
        weight = amplitude[fi, ti]
        if not float(weight.sum()):
            continue
        peak_frequency = float(freq[fi[int(np.argmax(weight))]])
        channel = 'left' if float(magnitude[0, fi, ti].sum()) > float(magnitude[1, fi, ti].sum()) else 'right'
        p = float(np.average(prominence[fi, ti], weights=weight))
        d = float(np.average(difference[fi, ti], weights=weight))
        persistence = min(1., len(np.unique(ti)) / 12.)
        score = p/(p+30.)*.45 + d*.35 + persistence*.20
        temporal = 20*np.log10((amplitude[fi, ti] + 1e-8) / (time_background[fi] + 1e-8))
        global_excess = 20*np.log10((float(np.average(weight, weights=weight)) + 1e-8) / (median_level + 1e-8))
        found.append({'start': round(max(0., float(times[ti.min()] - n/rate/2)), 3),
                      'end': round(min(len(audio)/rate, float(times[ti.max()] + n/rate/2)), 3),
                      'frequency_hz': round(peak_frequency, 1), 'channel': channel,
                      'score': round(score, 3), 'prominence_db': round(p, 1),
                      'channel_difference': round(d, 3), 'support_frames': int(len(np.unique(ti))),
                      'temporal_excess_db': float(np.clip(np.average(temporal, weights=weight), -30, 80)),
                      'global_excess_db': float(np.clip(global_excess, -30, 80))})
    found.sort(key=lambda x: x['score'], reverse=True)
    selected = []
    for item in found:
        if any(same_event(item, old) for old in selected):
            continue
        selected.append(item)
        if len(selected) == limit:
            break
    return selected


def candidate_lists(raw, *, profile='adaptive', limit=DEFAULT_PER_CHANNEL_VARIANT):
    audio, rate = read_audio(raw)
    adjusted, gain = equalize(audio, rate)
    return {'version': VERSION, 'duration': round(len(audio)/rate, 3),
            'original': detect(audio, rate, profile=profile, limit=limit),
            'adjusted': detect(adjusted, rate, profile=profile, limit=limit),
            'gain_adjustment': gain}


def pool(original, adjusted, *, max_candidates=24):
    """Interleave all available candidates and deduplicate neighbouring events."""
    max_candidates = max(0, min(int(max_candidates), 48))
    if not max_candidates:
        return []
    result = []
    for index in range(max(len(original), len(adjusted))):
        for sequence, source in ((adjusted, 'gain_adjusted'), (original, 'original')):
            if index < len(sequence) and not any(same_event(sequence[index], x) for x in result):
                result.append(dict(sequence[index], source=source))
                if len(result) == max_candidates:
                    return result
    return result


