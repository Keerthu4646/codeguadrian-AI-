"""Init container: downloads community dashboards from grafana.com by ID, adapts them
to this stack's Prometheus datasource (uid 'prometheus') and writes them where Grafana's
file provisioning picks them up. If grafana.com is unreachable, the copies in vendor/
are used instead, so the stack also starts offline.

Edit DASHBOARDS to add any other dashboard from https://grafana.com/grafana/dashboards/
"""
import json
import re
import sys
import urllib.request
from pathlib import Path

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else '/out')
VENDOR = Path(__file__).parent / 'vendor'
DASHBOARDS = [  # (grafana.com id, file name, why)
    (16110, '16110-fastapi-observability.json', 'HTTP metrics of every CodeGuardian FastAPI service'),
    (14282, '14282-cadvisor-exporter.json', 'CPU / memory / network of every container'),
    (1860, '1860-node-exporter-full.json', 'Docker host metrics'),
]
DS_UID = 'prometheus'


def download(gid: int) -> dict:
    url = f'https://grafana.com/api/dashboards/{gid}/revisions/latest/download'
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.loads(r.read())


def adapt(d: dict) -> dict:
    # 1. Drop panels that need Loki/Tempo (this stack only runs Prometheus).
    def needs_other_ds(p):
        ds = json.dumps(p.get('datasource')) + json.dumps([t.get('datasource') for t in p.get('targets', [])])
        return 'loki' in ds.lower() or 'tempo' in ds.lower()
    def clean(panels):
        out = []
        for p in panels:
            if not needs_other_ds(p):
                if 'panels' in p:
                    p['panels'] = clean(p['panels'])
                out.append(p)
        return out
    d['panels'] = clean(d.get('panels', []))
    # 2. Point import-time Prometheus inputs (e.g. ${DS_PROMETHEUS}) at our datasource uid.
    prom_inputs = [i['name'] for i in d.pop('__inputs', []) if i.get('pluginId') == 'prometheus']
    text = json.dumps(d)
    for name in prom_inputs:
        text = text.replace('${%s}' % name, DS_UID)
    text = re.sub(r'\$\{DS_[A-Z0-9_]*PROM[A-Z0-9_]*\}', DS_UID, text)
    d = json.loads(text)
    d['id'] = None
    return d


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for gid, name, why in DASHBOARDS:
        try:
            d, src = download(gid), 'grafana.com'
        except Exception as e:
            fallback = VENDOR / name
            if not fallback.exists():
                print(f'[skip] {gid} {name}: download failed ({e}) and no vendor copy')
                continue
            d, src = json.loads(fallback.read_text()), f'vendor copy ({e.__class__.__name__})'
        d = adapt(d)
        (OUT / name).write_text(json.dumps(d, indent=1))
        print(f'[ok] {gid} "{d.get("title")}" from {src} -> {name}  ({why})')


if __name__ == '__main__':
    main()
