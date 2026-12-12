"""Sanity checks for standalone experimental ridge detection."""
import sys
from pathlib import Path
import numpy as np
from scipy import signal
sys.path.insert(0,str(Path(__file__).resolve().parent))
import stereo_spectral_track_baseline as ridge

def test_silence_has_no_tracks():
    assert ridge.tracks(np.zeros((2*ridge.RATE,2))) == []

def test_clean_chirp_is_matched():
    rate=ridge.RATE;t=np.arange(8*rate)/rate
    audio=np.random.default_rng(42).normal(0,.001,(len(t),2));mask=(t>=2)&(t<3)
    audio[mask,0]+=.2*signal.chirp(t[mask]-2,700,1,2000)
    truth={'channel':'left','start':2.,'end':3.,'frequency_min_hz':700.,'frequency_max_hz':2000.}
    assert any(ridge.is_chirp_hit(track,truth) for track in ridge.tracks(audio))
    truth['channel']='right'
    assert not any(ridge.is_chirp_hit(track,truth) for track in ridge.tracks(audio) if track['channel']=='left')
