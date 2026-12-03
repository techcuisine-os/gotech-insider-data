"""Caută site-ul oficial pentru firmele non-IT din baza GoTech Insider (în ordinea cifrei de afaceri).
Lista vine din baza de date pe shard-uri (rulări paralele), iar rezultatele se trimit înapoi după fiecare lot,
prin funcția edge firms-web-ingest, autentificată cu tokenul OIDC al GitHub (fără secrete).
Un site e acceptat doar dacă afișează CUI-ul firmei (vezi scripts/websearch.py)."""
import json, os, socket, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(__file__))
from websearch import find_site

SB = 'https://xubjpmanwcldkhkdzqfs.supabase.co'
MIN_CA = int(os.environ.get('MIN_CA', '1000000'))
SHARD, SHARDS = int(os.environ.get('SHARD', '0')), int(os.environ.get('SHARDS', '1'))
BUDGET = int(os.environ.get('WEB_SECONDS', '10800'))
LOT = 1000
if not os.environ.get('ACTIONS_ID_TOKEN_REQUEST_URL'): sys.exit('rulează doar în GitHub Actions cu permissions: id-token: write')


def oidc():
    u = os.environ['ACTIONS_ID_TOKEN_REQUEST_URL'] + '&audience=gotech-insider-web'
    r = urllib.request.Request(u, headers={'Authorization': 'bearer ' + os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']})
    return json.loads(urllib.request.urlopen(r, timeout=30).read())['value']


def call(body):
    for a in range(5):
        try:
            req = urllib.request.Request(SB + '/functions/v1/firms-web-ingest', data=json.dumps(body).encode(), method='POST',
                                         headers={'x-github-oidc': oidc(), 'Content-Type': 'application/json'})
            return json.loads(urllib.request.urlopen(req, timeout=120).read())
        except Exception as e:
            print('retry', body.get('action'), e, file=sys.stderr); time.sleep(10 * (a + 1))
    raise RuntimeError('firms-web-ingest indisponibil')


socket.setdefaulttimeout(8)
t0 = time.time(); total = found = 0
while time.time() - t0 < BUDGET:
    todo = call({'action': 'todo', 'min_ca': MIN_CA, 'shard': SHARD, 'shards': SHARDS, 'limit': LOT})
    if not todo: print('gata, nu mai sunt firme de verificat'); break
    with ThreadPoolExecutor(96) as ex:
        res = list(ex.map(lambda r: find_site(r['cui'], r['n']), todo))
    rows = [{'cui': r['cui'], 'u': u} for r, u in zip(todo, res)]
    out = call({'action': 'apply', 'rows': rows})
    total += len(rows); found += out.get('found', 0)
    print(f'shard {SHARD}/{SHARDS}: verificate {total}, site-uri noi {found}, {int(time.time() - t0)} s', flush=True)
