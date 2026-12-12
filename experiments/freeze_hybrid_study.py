"""Freeze the hybrid addendum before any held-out result is generated."""
from pathlib import Path
import json
import generate_adaptive_cases as cases

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT/'experiments/adaptive_study'


def main():
    output = ART/'hybrid_freeze.json'
    if output.exists() or (ART/'holdout_report.json').exists() or (ART/'hybrid_holdout_report.json').exists():
        raise FileExistsError('Preserving freeze or existing held-out result')
    cases.check_freeze()
    paths = ['backend/stereo_adaptive_hybrid.py', 'backend/stereo_locator_adaptive.py',
             'backend/stereo_adaptive_ranker.py', 'backend/stereo_locator_snr_model.py',
             'backend/stereo_snr_model.json', 'experiments/HYBRID_ADDENDUM.md',
             'experiments/freeze_hybrid_study.py', 'experiments/evaluate_hybrid_study.py',
             'experiments/evaluate_adaptive_ranker.py', 'experiments/adaptive_study/freeze.json',
             'experiments/adaptive_study/model.json', 'experiments/snr_study/model.json']
    value = {'experiment': 'adaptive-hybrid-v1', 'hashes_sha256': {name: cases.sha(ROOT/name) for name in paths},
             'note': 'Frozen after known game-audio check, before any new-site test summary.'}
    output.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
    print('HYBRID_PRETEST_FROZEN files=', len(paths), flush=True)


if __name__ == '__main__':
    main()
