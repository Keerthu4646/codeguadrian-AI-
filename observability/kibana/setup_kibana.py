"""One-shot container: waits for Kibana, then creates
  - the data view  "CodeGuardian logs"  (codeguardian-logs-*, time field @timestamp), set as default
  - 4 saved searches (all logs, errors/warnings, workflow steps, A2A calls)
  - the dashboard  "CodeGuardian AI - Logs"  with those searches
  - optional (KIBANA_SLACK_ALERTS=true): a Slack connector and the Kibana rule
    "CodeGuardian - error logs to Slack" (Elasticsearch query, more than 5 ERROR/CRITICAL lines in 5 min).
    Kibana's Slack connector needs a Gold+ license, so this starts Elasticsearch's free 30-day trial.
    Without it, error logs still reach Slack through Logstash and Grafana (see SLACK.md).
Safe to run again (everything is overwritten). Uses only the Python standard library.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

KIBANA = os.environ.get('KIBANA_URL', 'http://kibana:5601').rstrip('/')
DV_ID = 'codeguardian-logs'
HEADERS = {'kbn-xsrf': 'true', 'Content-Type': 'application/json'}


def call(method: str, path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(KIBANA + path, method=method, headers=HEADERS,
                                 data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b'{}')


def wait_for_kibana(timeout: int = 600) -> None:
    start = time.time()
    while time.time() - start < timeout:
        try:
            status = call('GET', '/api/status')
            if status.get('status', {}).get('overall', {}).get('level') == 'available':
                print('Kibana is available')
                return
        except Exception:
            pass
        print('waiting for Kibana...', flush=True)
        time.sleep(10)
    sys.exit('Kibana did not become available')


def saved_search(sid: str, title: str, query: str, columns: list[str], description: str) -> None:
    source = {'query': {'query': query, 'language': 'kuery'}, 'filter': [],
              'indexRefName': 'kibanaSavedObjectMeta.searchSourceJSON.index'}
    call('POST', f'/api/saved_objects/search/{sid}?overwrite=true', {
        'attributes': {'title': title, 'description': description, 'columns': columns,
                       'sort': [['@timestamp', 'desc']],
                       'kibanaSavedObjectMeta': {'searchSourceJSON': json.dumps(source)}},
        'references': [{'name': 'kibanaSavedObjectMeta.searchSourceJSON.index',
                        'type': 'index-pattern', 'id': DV_ID}]})
    print(f'saved search: {title}')


def dashboard(searches: list[tuple[str, int, int, int, int]]) -> None:
    panels, refs = [], []
    for i, (sid, x, y, w, h) in enumerate(searches):
        pid = f'p{i}'
        panels.append({'type': 'search', 'panelIndex': pid, 'embeddableConfig': {},
                       'gridData': {'x': x, 'y': y, 'w': w, 'h': h, 'i': pid},
                       'panelRefName': f'panel_{pid}'})
        refs.append({'name': f'panel_{pid}', 'type': 'search', 'id': sid})
    call('POST', '/api/saved_objects/dashboard/codeguardian-logs-dashboard?overwrite=true', {
        'attributes': {'title': 'CodeGuardian AI - Logs',
                       'description': 'Logs of all CodeGuardian services (Logstash -> Elasticsearch)',
                       'panelsJSON': json.dumps(panels),
                       'optionsJSON': json.dumps({'useMargins': True, 'hidePanelTitles': False}),
                       'timeRestore': True, 'timeFrom': 'now-1h', 'timeTo': 'now',
                       'refreshInterval': {'pause': False, 'value': 10000},
                       'kibanaSavedObjectMeta': {'searchSourceJSON': json.dumps(
                           {'query': {'query': '', 'language': 'kuery'}, 'filter': []})}},
        'references': refs})
    print('dashboard: CodeGuardian AI - Logs')


ES = os.environ.get('ES_URL', 'http://elasticsearch:9200').rstrip('/')
SLACK_CONNECTOR_ID = 'codeguardian-slack'
SLACK_RULE_ID = 'codeguardian-error-logs-slack'


def es_call(method: str, path: str) -> dict:
    req = urllib.request.Request(ES + path, method=method, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b'{}')


def slack_alerting() -> None:
    """Kibana alerting -> Slack (opt-in). Never fails the rest of the setup."""
    if os.environ.get('KIBANA_SLACK_ALERTS', 'false').lower() not in ('1', 'true', 'yes'):
        print('Kibana Slack rule: skipped (set KIBANA_SLACK_ALERTS=true in .env to enable)')
        return
    url = os.environ.get('SLACK_WEBHOOK_URL_LOGS', '').strip()
    if not url.startswith('http') or 'NOT_CONFIGURED' in url:
        print('Kibana Slack rule: skipped (SLACK_WEBHOOK_URL is not set in .env)')
        return
    try:
        lic = es_call('GET', '/_license').get('license', {})
        if lic.get('type') == 'basic':
            r = es_call('POST', '/_license/start_trial?acknowledge=true')
            print('Elasticsearch trial license (30 days, needed for the Kibana Slack connector):',
                  r.get('trial_was_started'), r.get('error_message', ''))
        else:
            print(f"Elasticsearch license: {lic.get('type')} ({lic.get('status')})")

        connector = {'name': 'CodeGuardian Slack', 'secrets': {'webhookUrl': url}}
        try:
            call('POST', f'/api/actions/connector/{SLACK_CONNECTOR_ID}', {**connector, 'connector_type_id': '.slack'})
        except urllib.error.HTTPError as e:
            if e.code != 409:                        # 409 = exists already: update the URL
                raise
            call('PUT', f'/api/actions/connector/{SLACK_CONNECTOR_ID}', connector)
        print('connector: CodeGuardian Slack')

        try:
            call('DELETE', f'/api/alerting/rule/{SLACK_RULE_ID}')
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
        message = (':scroll: *{{context.title}}*\n{{context.message}}\n'
                   '<{{context.link}}|Open the matching log lines in Kibana>')
        call('POST', f'/api/alerting/rule/{SLACK_RULE_ID}', {
            'name': 'CodeGuardian - error logs to Slack',
            'rule_type_id': '.es-query',
            'consumer': 'stackAlerts',
            'tags': ['codeguardian', 'slack'],
            'schedule': {'interval': '1m'},
            'params': {
                'searchType': 'esQuery',
                'index': ['codeguardian-logs-*'],
                'timeField': '@timestamp',
                'esQuery': json.dumps({'query': {'bool': {'filter': [
                    {'terms': {'level': ['ERROR', 'CRITICAL']}}]}}}),
                'size': 10,
                'threshold': [5],
                'thresholdComparator': '>',
                'timeWindowSize': 5,
                'timeWindowUnit': 'm',
                'excludeHitsFromPreviousRun': True,
            },
            'actions': [
                {'group': 'query matched', 'id': SLACK_CONNECTOR_ID, 'params': {'message': message},
                 'frequency': {'summary': False, 'notify_when': 'onActionGroupChange', 'throttle': None}},
                {'group': 'recovered', 'id': SLACK_CONNECTOR_ID,
                 'params': {'message': ':white_check_mark: *{{rule.name}}* recovered: error logs back under the threshold.'},
                 'frequency': {'summary': False, 'notify_when': 'onActionGroupChange', 'throttle': None}},
            ],
        })
        print('rule: CodeGuardian - error logs to Slack  (Kibana -> Stack Management -> Rules)')
    except urllib.error.HTTPError as e:
        print('Kibana Slack rule NOT created:', e.code, e.read().decode()[:400])
    except Exception as e:                           # noqa: BLE001 - optional feature, never fail setup
        print('Kibana Slack rule NOT created:', e)


def main() -> None:
    wait_for_kibana()
    call('POST', '/api/data_views/data_view', {'override': True, 'data_view': {
        'id': DV_ID, 'title': 'codeguardian-logs-*', 'name': 'CodeGuardian logs',
        'timeFieldName': '@timestamp'}})
    call('POST', '/api/data_views/default', {'data_view_id': DV_ID, 'force': True})
    print('data view: CodeGuardian logs (default)')

    saved_search('cg-all-logs', 'CodeGuardian - all logs', '',
                 ['service', 'level', 'scan_id', 'step', 'message'], 'Every log line from every service')
    saved_search('cg-errors', 'CodeGuardian - errors and warnings', 'level : ("ERROR" or "WARNING" or "CRITICAL")',
                 ['service', 'level', 'scan_id', 'message'], 'Problems only')
    saved_search('cg-steps', 'CodeGuardian - workflow steps', 'step : *',
                 ['scan_id', 'step', 'message', 'trace_id'], 'LangGraph steps of each scan, with duration')
    saved_search('cg-a2a', 'CodeGuardian - A2A calls', 'logger : "a2a" or message : "task received"',
                 ['service', 'scan_id', 'message'], 'Agent-to-agent calls between the services')
    try:
        dashboard([('cg-steps', 0, 0, 24, 18), ('cg-errors', 24, 0, 24, 18),
                   ('cg-a2a', 0, 18, 24, 18), ('cg-all-logs', 24, 18, 24, 18)])
    except urllib.error.HTTPError as e:              # the saved searches still work on their own
        print('dashboard not created:', e.read().decode()[:300])
    slack_alerting()
    print('Kibana setup complete: open http://localhost:15601')


if __name__ == '__main__':
    main()
