"""Experimental allocation: protect existing track alerts from replacement."""
def allocate_guard(existing,candidates,limit=3):
 existing=existing[:limit]
 original=existing+[('sweep',c) for c in candidates[:max(0,limit-len(existing))]]
 if len(existing)==limit and candidates and existing[-1][0]=='old':
  return original,existing[:limit-1]+[('sweep',candidates[0])],True
 return original,original,False
