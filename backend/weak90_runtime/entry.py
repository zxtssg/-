"""Inference-only adapter for the frozen weak90 research pipeline."""
from functools import lru_cache
from pathlib import Path
import hashlib,json
import joblib
import stereo_track_runtime as rt
from . import core,controls

VERSION='weak-sweep-rescue-v2'
HERE=Path(__file__).resolve().parent
MODEL_SHA256=hashlib.sha256((HERE/'model_sha256.json').read_bytes()+(HERE/'parameters.json').read_bytes()+rt.MODEL_SHA256.encode('ascii')).hexdigest()

@lru_cache(maxsize=1)
def _resources():
    params=json.loads((HERE/'parameters.json').read_text(encoding='utf8'))
    hashes=json.loads((HERE/'model_sha256.json').read_text(encoding='utf8'))
    models={}
    for filename,expected in hashes.items():
        path=HERE/'models'/filename
        if hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
            raise ValueError('弱扫频模型校验失败')
        models[filename]=joblib.load(path)
    return params,models

def infer_events(raw):
    params,model=_resources()
    _,rate=rt.detector.read_audio(raw)
    if rate!=22050:raise ValueError('弱扫频定位需要 22050 Hz 双声道录音')
    _,old=core.infer_frozen_long(raw,controls,model['wide.joblib'],model['tree.joblib'],params['tree'],model['chirp.joblib'],.5,params['treefloors']['selected'],params['chirpfloors']['selected'],params['widefloors'],params['tone']['base_cut'],params['tone']['scale_cuts']['long'])
    base=core.sweep_rescue_variants(raw,old,model['chirp.joblib'],cut=.9)['combined']
    events=core.binaural_protected_variants(raw,base,model['chirp.joblib'],model['model_dev_hist.joblib'],model['model_hard_extra.joblib'],model['weak_hist12.joblib'])['focus']
    events=core.empty_scene_residual_rescue(raw,events,model['long_hist.joblib'],model['residual_long_extra.joblib'],.95,.75)
    return core.empty_scene_fine_rescue(raw,events,model['residual_long_extra.joblib'],.37,3.)

def locate(raw):
    wave,rate=rt.detector.read_audio(raw)
    if rate!=22050 or len(wave)<8*rate:raise ValueError('弱扫频定位需要 8 秒 22050 Hz 双声道录音')
    events=infer_events(raw)
    return {'version':VERSION,'duration':len(wave)/rate,'candidates':[rt._render(event) for event in events],
            'experimental':True,'model_sha256':MODEL_SHA256}
