from sweep_guard_allocation import allocate_guard

def test_protects_track_and_never_exceeds_three():
 old=[('old',1),('old',2),('track',3)]; before,after,swapped=allocate_guard(old,[4]);assert before==after==old and not swapped
 old=[('old',1),('old',2),('old',3)];before,after,swapped=allocate_guard(old,[4]);assert swapped and after==[('old',1),('old',2),('sweep',4)] and len(after)==3

def test_free_slots_unchanged():
 b,a,s=allocate_guard([('old',1)],[2]);assert b==a==[('old',1),('sweep',2)] and not s
