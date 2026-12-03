"""Lista datornicilor ANAF (obligații fiscale restante, trimestrial): citește data/anaf-restante/*.json
(extrase din www.anaf.ro/restante în Chrome-ul lui Alex, pagina cere cod de validare) și le trimite la firms-ingest."""
import glob, json, os, sys, time, urllib.request

SB = 'https://xubjpmanwcldkhkdzqfs.supabase.co'
if not os.environ.get('ACTIONS_ID_TOKEN_REQUEST_URL'): sys.exit('rulează doar în GitHub Actions cu permissions: id-token: write')


def oidc():
    u = os.environ['ACTIONS_ID_TOKEN_REQUEST_URL'] + '&audience=gotech-insider-firms'
    r = urllib.request.Request(u, headers={'Authorization': 'bearer ' + os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']})
    return json.loads(urllib.request.urlopen(r, timeout=30).read())['value']


def call(rows, d):
    body = json.dumps({'action': 'debts_upsert', 'list_date': d, 'rows': rows}, ensure_ascii=False).encode()
    for a in range(6):
        try:
            req = urllib.request.Request(SB + '/functions/v1/firms-ingest', data=body, method='POST',
                                         headers={'x-github-oidc': oidc(), 'Content-Type': 'application/json'})
            return json.loads(urllib.request.urlopen(req, timeout=120).read())
        except Exception as e:
            print('retry', e, flush=True); time.sleep(10 * (a + 1))
    sys.exit('ingest eșuat')


for f in sorted(glob.glob('data/anaf-restante/*.json')):
    d = json.load(open(f))
    rows, n = d['rows'], 0
    for i in range(0, len(rows), 500):
        n += call(rows[i:i + 500], d['list_date']).get('upserted', 0)
    print(f, d['list_date'], len(rows), 'trimise,', n, 'salvate', flush=True)
