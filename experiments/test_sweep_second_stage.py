import numpy as np
from evaluate_sweep_second_stage import learn,predict,features

def track(slope, prominence):
 t=np.arange(40)*.012
 return {'times':t.tolist(),'frequencies':(1000+slope*t).tolist(),'score':10.,'mean_prominence_db':prominence,'mean_channel_difference':.7}

def test_feature_extraction_finite_and_logistic_separates():
 a=track(800,4);b=track(800,20);assert np.isfinite(features(a)).all(); m=learn([features(a)]*10+[features(b)]*10,[0]*10+[1]*10);assert predict(m,b)>predict(m,a);assert m['train_positives']==10 and m['train_negatives']==10
