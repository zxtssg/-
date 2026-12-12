from evaluate_sweep_alert_allocation import allocate

def test_full_replaces_only_third_when_candidate_exists():
 existing=[('old',1),('old',2),('track',3)]
 before,after,swapped=allocate(existing,[4])
 assert before==existing and after==[('old',1),('old',2),('sweep',4)] and swapped

def test_preserves_output_when_room_or_no_candidate():
 assert allocate([('old',1)],[2])==([('old',1),('sweep',2)],[('old',1),('sweep',2)],False)
 assert allocate([('old',1),('old',2),('old',3)],[])[2] is False
