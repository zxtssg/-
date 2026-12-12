import numpy as np

import sweep_path_accumulator as original
import weak_path_oracle as w
import audit_weak_path as audit


def test_sliced_trace_matches_reference_including_global_order():
    t = np.arange(3*w.RATE)/w.RATE
    x = np.random.default_rng(41).normal(0,.003,(len(t),2))
    u = np.clip(t-1,0,.9)
    x[:,1] += .01*((t>=1)&(t<=1.9))*np.sin(2*np.pi*(1550*u-300*u**2))
    truth = dict(start=1.,end=1.9,channel='right',frequency_start_hz=1550.,frequency_end_hz=1010.)
    f,tt,z = w.spectrum(x)
    top, stages = w.bank(w.whiten(z),f,tt,truth)
    ref = original.tracks(x)
    assert len(top)==len(ref)==3
    for a,b in zip(top,ref):
        for k in ('start','end','channel','slope_hz_s','score'):
            assert a[k]==b[k], k
        np.testing.assert_array_equal(a['frequencies'],b['frequencies'])
    assert stages['dense']['score'] >= stages['local_peak']['score'] >= stages['slope_top3']['score']
    assert stages['dense']['channel']=='right'


def test_known_centered_path_scores_match_reference_map_and_snr_gain():
    t = w.FFT/(2*w.RATE)+np.arange(170)*w.DT
    f = np.arange(7,232)*w.DF
    truth=dict(start=t[40],end=t[126],channel='left',frequency_start_hz=1100.,
               frequency_end_hz=1100.+300*(t[126]-t[40]))
    ev = np.random.default_rng(1).normal(size=(len(f),len(t))).astype(np.float32)
    center,frames,path=w.centers_and_truth_bins(f,t,truth)
    maps=w.score_map(ev,300.)
    expected=maps[path[:,w.HALF],center].max()
    got=w.oracle(ev,f,t,truth)
    assert got['anchored_grid_score']==expected
    # A pure component at half the background amplitude is -6.02 dB on the same TF bins.
    z=np.ones((2,len(f),len(t)),complex)
    np.testing.assert_allclose(audit.local_snr(1.5*z,z,f,t,truth,0),20*np.log10(.5),atol=1e-8)


def test_downstream_evidence_takes_priority_even_if_truth_score_is_low():
    o=dict(true_score=78.,anchored_grid_score=70.)
    b=dict.fromkeys(('global_top3','dedup','slope_top3','local_peak','dense'))
    assert w.label(o,b,78.)=='A_below_cut'   # equality does not pass the frozen cut
    assert w.label(dict(true_score=79.,anchored_grid_score=71.),b,78.)=='B_grid'
    for k,label in [('dense','B_peak_position'),('local_peak','C_per_slope_top3'),
                    ('slope_top3','C_dedup'),('dedup','C_global_top3'),('global_top3','C_slots')]:
        b[k]={'score':79.}
        assert w.label(o,b,78.)==label


def test_exposure_unique_and_shifted_nulls_do_not_wrap():
    windows=audit.windows(60.)
    assert len(windows)==8 and windows[-1]==(52.,54.,60.)
    assert sum(hi-lo for _,lo,hi in windows)==60.
    assert all(a[2]==b[1] for a,b in zip(windows,windows[1:]))
    q=dict(start=.6,end=1.5,channel='left',frequency_start_hz=400.,frequency_end_hz=520.)
    fake=dict(w.shifted_truths(q))
    assert 's-2' not in fake and 'hz-300' not in fake
    assert np.isclose(fake['s+2']['start'],2.6) and fake['hz+600']['frequency_end_hz']==1120.


def test_alert_accounting_keeps_overlap_flags_separate_from_first_strict():
    assert audit.entry_category(True,False,True,True)=='first_strict'
    assert audit.entry_category(True,True,True,True)=='repeat_strict'
    assert audit.entry_category(False,False,True,True)=='partial'
    assert audit.entry_category(False,False,False,True)=='paired_background'
    assert audit.entry_category(False,False,False,False)=='other'


def test_output_dedup_needs_coverage_of_new_line_and_compatible_slope():
    from check_weak_path_dedup import redundant
    def line(start,end,slope,shift=0.,ch='left'):
        t=np.arange(start,end,w.DT)
        return dict(start=t[0],end=t[-1],times=t,frequencies=1200.+(t-1)*slope+shift,
                    channel=ch,slope_hz_s=slope)
    c=line(1.,1.64,300.)
    assert redundant(c,line(.95,1.72,315.,15))
    assert not redundant(c,line(1.15,1.46,300.))  # the shorter witness cannot hide the longer trace
    assert not redundant(c,line(.95,1.72,300.,ch='right'))
    assert not redundant(c,line(.95,1.72,300.,shift=100.))
    assert not redundant(c,line(.95,1.72,0.))
    assert not redundant(c,line(.95,1.72,-100.))


def test_full_output_still_protects_all_three_old_alerts():
    from check_weak_path_dedup import choose
    assert choose(None,None,None,[('old',{})]*3)==[]
