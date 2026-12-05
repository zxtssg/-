from pathlib import Path
import yaml
root=Path('deploy/k8s');files=list(root.rglob('*.yaml'));docs=0
for f in files:
    try:
        for doc in yaml.safe_load_all(f.read_text(encoding='utf8')):
            if not isinstance(doc,dict):raise ValueError('expected mapping')
            docs+=1
    except Exception as e:raise SystemExit(f'{f}: {e}')
base=root/'base'
for name in ('mysql.yaml','migrate.yaml','api.yaml','worker.yaml','frontend.yaml'):
    for doc in yaml.safe_load_all((base/name).read_text(encoding='utf8')):
        if doc['kind'] in ('Deployment','StatefulSet'):
            pod=doc['spec']['template']['spec'];assert pod.get('terminationGracePeriodSeconds',0)>0
            for c in pod['containers']:
                assert c['resources']['requests'] and c['resources']['limits']
                assert c.get('readinessProbe') and c.get('livenessProbe')
print(f'YAML parse and local invariants OK: {len(files)} files, {docs} documents; Kubernetes schema and runtime NOT validated')
