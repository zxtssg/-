"""One frozen-model evaluation on the separate external soundscape dataset."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
from generate_light_cases import check_external_freeze,extractor_hashes
from train_light_ranker import evaluate

ROOT=Path(__file__).resolve().parents[1]
ART=ROOT/'experiments'/'light_model_study'
DATA=ROOT/'experiments'/'datasets'


def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    output=ART/'external_holdout_report.json'
    if output.exists():raise FileExistsError('External report already exists; preserve the first result')
    check_external_freeze(ART/'freeze.json')
    freeze=json.loads((ART/'freeze.json').read_text(encoding='utf8'))
    model=json.loads((ART/'model.json').read_text(encoding='utf8'))
    external=json.loads((DATA/'soundscape2026/manifest.json').read_text(encoding='utf8'))
    satp=json.loads((DATA/'satp/manifest_complete.json').read_text(encoding='utf8'))
    if {x['sha256'] for x in satp['files']}&{x['sha256'] for x in external['files']}:
        raise ValueError('Audio source appears in both development and test')
    rows=[];case_hashes={}
    for x in external['files']:
        path=DATA/'light_model_cases'/'external_holdout'/('external_'+x['id']+'.json')
        data=json.loads(path.read_text(encoding='utf8'))
        if (data['split']!='external_holdout' or data['source_sha256']!=x['sha256'] or
                data['extractor_hashes']!=extractor_hashes() or len(data['cases'])!=36):
            raise ValueError('Mismatched test cache: '+str(path))
        rows.extend(data['cases']);case_hashes[path.name]=sha(path)
    results={name:evaluate(rows,name,freeze['thresholds'][name],model if name=='model' else None)
             for name in ('v1','fusion','model')}
    conditions=('none','left_055','right_055')
    fusion=results['fusion']['summary'];candidate=results['model']['summary']
    no_loss=all(candidate[c]['top3_hits']>=fusion[c]['top3_hits'] for c in conditions)
    improves=any(candidate[c]['top3_hits']>=fusion[c]['top3_hits']+2 for c in conditions)
    no_excess_alert=all(candidate[c]['background_alerts']/candidate[c]['unmodified_background_cases'] <=
                        fusion[c]['background_alerts']/fusion[c]['unmodified_background_cases']+.05 for c in conditions)
    report={'dataset':external['dataset'],'dataset_doi':external['doi'],'audio_sources':len(external['files']),
            'cases':len(rows),'case_hashes_sha256':case_hashes,'model_sha256':sha(ART/'model.json'),
            'notes':['Audio background is real but target labels are synthetically injected tones.',
                     'Unmodified-background alert rate is not a validated real-world false positive rate.',
                     'Candidate-pool oracle is not model performance.',
                     'Ranking time excludes audio loading, STFT and candidate generation.',
                     'Multiple recordings share locations; observations are not all independent.'],
            'acceptance':{'no_condition_loses_hits':no_loss,'one_condition_improves_at_least_two':improves,
                          'background_alert_rate_not_over_five_percentage_points':no_excess_alert,
                          'metric_criteria_pass':no_loss and improves and no_excess_alert},
            'methods':results}
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps({'acceptance':report['acceptance'],
                      'summary':{k:v['summary'] for k,v in results.items()},
                      'median_cached_candidate_ranking_ms':{k:v['median_cached_candidate_ranking_ms'] for k,v in results.items()}},
                     ensure_ascii=False,indent=2),flush=True)
    print('EXTERNAL_REPORT',output,flush=True)


if __name__=='__main__':main()
