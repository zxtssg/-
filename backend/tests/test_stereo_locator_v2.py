"""Unit checks for experimental global channel-gain compensation."""
import io
from pathlib import Path
import sys
import wave
import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from test_game import close_database  # Configures a dedicated temporary SQLite database.
import stereo_locator_v2


def wav(samples):
    out=io.BytesIO()
    with wave.open(out,'wb') as w:
        w.setnchannels(2);w.setsampwidth(2);w.setframerate(22050)
        w.writeframes((np.clip(samples,-1,1)*32767).astype('<i2').tobytes())
    return out.getvalue()


def test_equalisation_is_bounded_and_finds_a_one_sided_signal():
    rate=22050;t=np.arange(rate*8)/rate;rng=np.random.default_rng(42)
    common=rng.normal(0,.015,len(t));x=np.column_stack([common,common])
    x[:,1]+=.02*np.sin(2*np.pi*2300*t)*((t>=3)&(t<5))
    x[:,1]*=.55
    result=stereo_locator_v2.locate(wav(x))
    assert result['version']==stereo_locator_v2.VERSION
    assert result['gain_adjustment']['left_factor']<.7
    assert result['gain_adjustment']['right_factor']==1
    assert any(c['channel']=='right' and abs(c['frequency_hz']-2300)<20 for c in result['candidates'])


def test_silence_and_real_one_sided_signal_are_not_divided_by_zero():
    t=np.arange(2*22050)/22050
    x=np.column_stack((np.zeros(len(t)),.02*np.sin(2*np.pi*1500*t)))
    result=stereo_locator_v2.locate(wav(x))
    assert result['gain_adjustment']['valid_frames']==0
    assert result['gain_adjustment']['left_factor']==result['gain_adjustment']['right_factor']==1
    assert result['candidates']
    assert stereo_locator_v2.locate(wav(np.zeros_like(x)))['candidates']==[]


def test_rejects_mono():
    out=io.BytesIO()
    with wave.open(out,'wb') as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(22050);w.writeframes(bytes(22050*2))
    with pytest.raises(ValueError,match='双声道'):
        stereo_locator_v2.locate(out.getvalue())


def test_current_game_audio_remains_detectable():
    import main
    result=stereo_locator_v2.locate(main.sound())
    assert any(c['channel']=='right' and abs(c['frequency_hz']-2400)<20 and
               c['start']<4.2 and c['end']>5.8 for c in result['candidates'])
