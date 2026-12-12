import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import stereo_track_conservative_link as link

def track(start, slope, channel=0):
    t=[start+i*.012 for i in range(5)]
    return {'start':t[0], 'end':t[-1], 'times':t, 'frequencies':[1000+slope*x for x in t], 'channel':channel,'support_frames':5,'mean_prominence_db':8.,'mean_channel_difference':.5,'score':1.}

def test_connects_consistent_fragments_preserves_points():
    a,b=track(0,500),track(.10,500)
    result=link.link_fragments([a,b])
    assert len(result)==3 and result[-1]['times']==a['times']+b['times']

def test_rejects_different_channel_and_reverse_slope():
    a=track(0,500); b=track(.10,500,1)
    assert len(link.link_fragments([a,b]))==2
    b=track(.10,-500); b['frequencies']=[1050-500*(x-.10) for x in b['times']]
    assert len(link.link_fragments([a,b]))==2
