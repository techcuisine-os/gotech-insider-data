"""Date suplimentare ONRC pentru firmele din data/firme: activitățile CAEN autorizate și reprezentanții legali (cu o cheie anonimă pentru rețeaua de legături).
Sursa: exportul deschis ONRC de pe data.gov.ro (OD_CAEN_AUTORIZAT, OD_REPREZENTANTI_LEGALI).
Datele merg direct în baza de date prin funcția edge onrc-ingest, NU în fișierele publice. Autentificarea e
tokenul OIDC semnat de GitHub pentru acest workflow (fără secrete):
numele reprezentanților se afișează mascat, iar complet doar pentru conturile plătite.
Nu păstrăm data sau locul nașterii, doar numele și calitatea."""
import csv, glob, hashlib, json, os, re, sys, time, urllib.parse, urllib.request

csv.field_size_limit(10**8)
SB = 'https://xubjpmanwcldkhkdzqfs.supabase.co'
KEY = 'sb_publishable_J7Z2tH44cFh1NqgA_C-R8A_iv9oS166'
PROXY = SB + '/functions/v1/seap-proxy?forceFunctionRegion=eu-central-1&u='
UA = {'User-Agent': 'GoTech-Insider/1.0 (+https://insider.gotech.world)'}
TMP = '/tmp/onrc'; os.makedirs(TMP, exist_ok=True)
if not os.environ.get('ACTIONS_ID_TOKEN_REQUEST_URL'): sys.exit('rulează doar în GitHub Actions cu permissions: id-token: write')


def oidc():
    u = os.environ['ACTIONS_ID_TOKEN_REQUEST_URL'] + '&audience=gotech-insider-onrc'
    r = urllib.request.Request(u, headers={'Authorization': 'bearer ' + os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']})
    return json.loads(urllib.request.urlopen(r, timeout=30).read())['value']


def op(url, timeout=600):
    if url.startswith('https://data.gov.ro/'):
        url = PROXY + urllib.parse.quote(url, safe='')
    for a in range(6):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout)
        except Exception as e:
            print('retry', url[-90:], e, file=sys.stderr); time.sleep(20 * (a + 1))
    raise RuntimeError('download failed ' + url)


def download(url, name):
    p = os.path.join(TMP, name)
    if os.path.exists(p) and os.path.getsize(p) > 1000: return p
    with op(url) as r, open(p, 'wb') as f:
        while True:
            b = r.read(1 << 20)
            if not b: break
            f.write(b)
    print('descărcat', name, os.path.getsize(p) // 1024, 'KB')
    return p


def read_csv(path):
    raw = open(path, 'rb').read(200000)
    enc = 'utf-8-sig'
    try: raw.decode('utf-8')
    except UnicodeDecodeError: enc = 'cp1250'
    first = raw.decode(enc, 'replace').split('\n', 1)[0]
    delim = max('^;,|\t', key=first.count)
    rd = csv.reader(open(path, encoding=enc, errors='replace', newline=''), delimiter=delim, quotechar='"')
    head = [h.strip().upper() for h in next(rd)]
    print(os.path.basename(path), delim, head)
    for f in rd:
        yield dict(zip(head, (x.strip() for x in f)))


def col(r, *keys, avoid=()):
    for k in r:
        if all(x in k for x in keys) and not any(a in k for a in avoid): return k


res = json.loads(op('https://data.gov.ro/api/3/action/package_search?' + urllib.parse.urlencode(
    {'fq': 'organization:onrc', 'sort': 'metadata_created desc', 'rows': 12})).read())['result']['results']
od = nom = None
for p in res:
    R = {(r.get('name') or r['url'].rsplit('/', 1)[-1]).upper(): r['url'] for r in p['resources']}
    if not od and any('OD_REPREZENTANTI_LEGALI' in k for k in R): od = R; print('export ONRC:', p['title'])
    if not nom and any('N_CAEN' in k for k in R): nom = R
pick = lambda R, key: next((v for k, v in R.items() if key in k), None)

# firmele noastre: nr. de înregistrare -> CUI (din fișierele publice generate de scripts/firme.py)
# fișierele sunt publice pe site (/data/firme/); le citim de acolo, ca acest repository să nu le copieze
SITE = 'https://insider.gotech.world/data/firme/'
def site_json(name):
    return json.loads(urllib.request.urlopen(urllib.request.Request(SITE + name, headers=UA), timeout=120).read())
regno = {}
for part in site_json('index.json')['files']:
    for r in site_json(part['file']):
        if r.get('reg'): regno[r['reg'].strip().upper()] = r['cui']
print('firme:', len(regno))

caen_name = {}
if nom and pick(nom, 'N_CAEN'):
    for r in read_csv(download(pick(nom, 'N_CAEN'), 'n_caen.csv')):
        k = [v for kk, v in r.items() if 'CLASA' in kk or kk in ('COD', 'COD_CAEN', 'CAEN')]
        d = [v for kk, v in r.items() if 'DEN' in kk]
        ver = [v for kk, v in r.items() if 'VERSIUNE' in kk]
        if k and d and re.fullmatch(r'\d{4}', k[0]): caen_name[(ver[0] if ver else '', k[0])] = d[0]
by_code = {}
for (v, c), d in sorted(caen_name.items(), key=lambda x: (len(x[0][0]), x[0][0])): by_code[c] = d   # cea mai nouă versiune câștigă

out = {}
# activitățile autorizate
n = 0
for r in read_csv(download(pick(od, 'OD_CAEN_AUTORIZAT'), 'od_caen_autorizat.csv')):
    cr = col(r, 'COD_INMATRICULARE') or col(r, 'INMATRICULARE')
    cui = regno.get((r.get(cr) or '').strip().upper())
    if not cui: continue
    kc = col(r, 'CAEN', avoid=('VER',)); kv = col(r, 'VER')
    code = re.sub(r'\D', '', r.get(kc) or '')
    if len(code) != 4: continue
    d = caen_name.get((r.get(kv) or '', code)) or by_code.get(code, '')
    lst = out.setdefault(cui, {'cui': cui}).setdefault('c2', [])
    if all(x[0] != code for x in lst): lst.append([code, d]); n += 1
print('activități autorizate:', n)

# reprezentanții legali: doar nume și calitate
n = 0
for r in read_csv(download(pick(od, 'OD_REPREZENTANTI_LEGALI'), 'od_reprezentanti_legali.csv')):
    cr = col(r, 'COD_INMATRICULARE') or col(r, 'INMATRICULARE')
    cui = regno.get((r.get(cr) or '').strip().upper())
    if not cui: continue
    kn = col(r, 'PERSOANA') or col(r, 'NUME', avoid=('NASTERE',)) or col(r, 'DENUMIRE')
    kq = col(r, 'CALITATE') or col(r, 'FUNCTIE')
    name = re.sub(r'\s+', ' ', r.get(kn) or '').strip()
    if not name: continue
    # cheia persoanei: hash din nume + data și locul nașterii, ca să deosebim omonimele în rețea.
    # Datele nașterii nu pleacă de aici; serverul mai aplică un HMAC cu cheie secretă peste hash.
    born = [re.sub(r'\s+', ' ', (r.get(k) or '').strip().upper()) for k in ('DATA_NASTERE', 'LOCALITATE_NASTERE', 'JUDET_NASTERE', 'TARA_NASTERE')]
    pk = hashlib.sha256('|'.join([name.upper()] + born).encode()).hexdigest() if born[0] else ''
    lst = out.setdefault(cui, {'cui': cui}).setdefault('r', [])
    if len(lst) < 30 and all(x[0] != name for x in lst): lst.append([name, (r.get(kq) or '').strip().lower(), pk]); n += 1
print('reprezentanți:', n, 'firme cu date:', len(out))

rows = list(out.values())
for i in range(0, len(rows), 1500):
    body = json.dumps({'rows': rows[i:i + 1500]}).encode()
    req = urllib.request.Request(SB + '/functions/v1/onrc-ingest', data=body, method='POST',
                                 headers={'x-github-oidc': oidc(), 'Content-Type': 'application/json'})
    for a in range(4):
        try:
            print(i, urllib.request.urlopen(req, timeout=120).read().decode()[:100]); break
        except Exception as e:
            print('retry ingest', e, file=sys.stderr); time.sleep(10 * (a + 1))
    else:
        sys.exit('ingest eșuat')
print('gata')
