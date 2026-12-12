"""Run the original evaluation with conservative linker; separate output."""
import evaluate_track_optimization as ev
import stereo_track_conservative_link as new
if __name__=='__main__':
    ev.OUT=ev.ART/'track_conservative_validation.json'
    ev.opt.link_fragments=new.link_fragments
    ev.main()
