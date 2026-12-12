from pathlib import Path
import sys
import tempfile
import numpy as np
import pytest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'backend'));sys.path.insert(0,str(ROOT/'experiments'))
from stereo_light_ranker import VERSION,FEATURES,features,pool,rank,score_candidates
from stereo_locator_v2_fusion import merge
from train_light_ranker import fit,threshold,evaluate
from generate_light_cases import check_external_freeze


def c(hz,prominence=10,diff=.5,support=8,source=None):
    d={'frequency_hz':hz,'start':1.0,'end':2.0,'channel':'right','score':.5,
       'prominence_db':prominence,'channel_difference':diff,'support_frames':support}
    if source:d['source']=source
    return d


def test_pool_matches_fusion_prefix_and_deduplicates():
    a=[c(1000),c(2000),c(3000)];b=[c(1010),c(4000),c(5000)]
    candidates=pool(a,b)
    assert len(candidates)==5 and candidates[:3]==merge(a,b)
    assert candidates[0]['source']=='gain_adjusted'


def test_features_do_not_expose_label_or_absolute_frequency():
    a=c(500,source='original');b={**a,'frequency_hz':4000,'start':4.,'end':5.,'source_id':'secret'}
    assert np.array_equal(features(a),features(b))
    assert len(FEATURES)==6


def test_logistic_fit_and_model_validation():
    rng=np.random.default_rng(123)
    x=np.r_[rng.normal(-1,.05,(12,6)),rng.normal(1,.05,(12,6))]
    y=np.r_[np.zeros(12),np.ones(12)]
    model=fit(x,y,.001)
    assert model['version']==VERSION and model['features']==list(FEATURES)
    z=(x-np.asarray(model['mean']))/np.asarray(model['scale'])
    assert np.mean(z[:12]@model['weights']+model['bias']) < np.mean(z[12:]@model['weights']+model['bias'])
    invalid={**model,'scale':[0]*6}
    with pytest.raises(ValueError,match='values'):score_candidates([c(1000,source='original')],invalid)
    assert rank([],model)==[]


def test_threshold_uses_only_no_injection_cases():
    rows=[{'source':'s','offset_s':i,'kind':'natural','condition':'none','truth':None,
           'original':[dict(c(1000),score=float(i)/100)],'adjusted':[]} for i in range(1,11)]
    # 90th percentile with strict > makes only the highest score alert.
    assert threshold(rows,'v1')==.09
    summary=evaluate(rows,'v1',.09)['summary']['none']
    assert summary['background_alerts']==1 and summary['unmodified_background_cases']==10


def test_external_extraction_rejects_unfrozen_model():
    temp_root=ROOT/'experiments'/'test-tmp';temp_root.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='light-freeze-',dir=temp_root) as directory:
        path=Path(directory)/'freeze.json';path.write_text('{"experiment":"not-frozen"}',encoding='utf8')
        with pytest.raises(ValueError,match='freeze'):
            check_external_freeze(path)
