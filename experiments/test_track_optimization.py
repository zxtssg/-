"""Experimental track ablation unit tests."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import stereo_track_optimization_experiment as t

def fragment(start,channel='left',offset=0):
 times=[start+i*t.HOP for i in range(8)];freq=[800+1000*x+offset for x in times]
 return {'start':times[0],'end':times[-1],'channel':channel,'times':times,'frequencies':freq,'score':1.,'support_frames':len(times),'mean_prominence_db':10.,'mean_channel_difference':.5}
def test_link_keeps_real_points_only():
 a=fragment(1);b=fragment(1.12);out=t.link_fragments([a,b]);joined=[x for x in out if x.get('parts')==2];assert len(joined)==1;assert len(joined[0]['times'])==16;assert t.rescored(joined[0])>0

def test_no_link_wrong_channel_or_distance():
 a=fragment(1);assert not any(x.get('parts') for x in t.link_fragments([a,fragment(1.12,'right')]));assert not any(x.get('parts') for x in t.link_fragments([a,fragment(1.12,offset=1000)]))

def test_gap_not_counted_as_match():
 a=fragment(1);b=fragment(1.12);x=[z for z in t.link_fragments([a,b]) if z.get('parts')==2][0];truth={'channel':'left','start':1.09,'end':1.11,'frequency_hz':1900};assert not t.actual_match(x,truth,'tone')
