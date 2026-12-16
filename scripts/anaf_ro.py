"""Starea fiscală ANAF (activă / inactivă / radiată, TVA, RO e-Factura) pentru toate firmele din România.
Rulează în GitHub Actions (.github/workflows/anaf-ro.yml). Lista de CUI-uri și salvarea trec prin edge function-ul
firms-ingest, autentificat cu tokenul OIDC al workflow-ului (fără secrete). Se reia singur de unde a rămas:
verifică doar firmele cu starea ANAF mai veche de 25 de zile. ANAF cere cel mult 100 de CUI-uri pe cerere și o cerere pe secundă.
"""
import os, sys, json, time, datetime, urllib.request

ING = 'https://xubjpmanwcldkhkdzqfs.supabase.co/functions/v1/firms-ingest'
BUDGET = float(os.environ.get('BUDGET_MIN', '320')) * 60
UA = {'User-Agent': 'GoTechInsider/1.0 (+https://insider.gotech.world)'}
if not os.environ.get('ACTIONS_ID_TOKEN_REQUEST_URL'): sys.exit('rulează doar în GitHub Actions cu permissions: id-token: write')
T0 = time.time()
_tok = {'t': None, 'at': 0}

def oidc():
    if not _tok['t'] or time.time() - _tok['at'] > 240:
        u = os.environ['ACTIONS_ID_TOKEN_REQUEST_URL'] + '&audience=gotech-insider-firms'
        r = urllib.request.Request(u, headers={'Authorization': 'bearer ' + os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']})
        _tok['t'] = json.loads(urllib.request.urlopen(r, timeout=30).read())['value']; _tok['at'] = time.time()
    return _tok['t']

def call(payload):
    for a in range(6):
        try:
            r = urllib.request.Request(ING, data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json', 'x-github-oidc': oidc()})
            return json.loads(urllib.request.urlopen(r, timeout=120).read())
        except Exception as e:
            print('retry ingest', payload.get('action'), e); time.sleep(15 * (a + 1))
    sys.exit('ingest eșuat: ' + str(payload.get('action')))

def anaf(batch, today):
    body = json.dumps([{'cui': int(c), 'data': today} for c in batch]).encode()
    for a in range(6):
        try:
            req = urllib.request.Request('https://webservicesp.anaf.ro/api/PlatitorTvaRest/v9/tva', data=body, headers={**UA, 'Content-Type': 'application/json'})
            return json.loads(urllib.request.urlopen(req, timeout=60).read())
        except Exception as e:
            print('ANAF reîncerc', e); time.sleep(20 * (a + 1))
    return None

today = datetime.date.today().isoformat()
after, done, found = '', 0, 0
while time.time() - T0 < BUDGET:
    todo = call({'action': 'anaf_todo', 'after': after, 'limit': 5000})
    if not todo: print('gata, nu mai sunt firme de verificat'); break
    out = []
    for i in range(0, len(todo), 100):
        if time.time() - T0 > BUDGET: break
        batch = todo[i:i + 100]
        d = anaf(batch, today)
        if not isinstance(d, dict) or not (d.get('found') or d.get('notFound')):
            if out: call({'action': 'anaf_apply', 'rows': out})
            sys.exit(f'::error::ANAF indisponibil sau răspuns gol. Verificate anterior: {done}. Reluare la următoarea rulare.')
        for x in d.get('found', []):
            g = x.get('date_generale', {}) or {}; si = x.get('stare_inactiv') or {}
            a = {'d': today, 'tva': bool((x.get('inregistrare_scop_Tva') or {}).get('scpTVA')),
                 'inactiv': bool(si.get('statusInactivi')), 'stare': g.get('stare_inregistrare', '') or '',
                 'radiat': si.get('dataRadiere', '') or '',
                 'ef': bool(g.get('statusRO_e_Factura')), 'efd': g.get('data_inreg_Reg_RO_e_Factura', '') or ''}
            out.append({'cui': str(g.get('cui')), 'a': a}); found += 1
        for c in d.get('notFound', []):
            out.append({'cui': str(c), 'a': {'d': today, 'nf': 1}})
        done += len(batch); after = batch[-1]
        time.sleep(1.1)
        if len(out) >= 50:
            call({'action': 'anaf_apply', 'rows': out}); out = []
    if out: call({'action': 'anaf_apply', 'rows': out})
    print(f'verificate {done}, găsite la ANAF {found}, ultimul CUI {after}, {int((time.time() - T0) / 60)} min', flush=True)
print('total verificate', done)
