"""Toate firmele din România (în afară de IT și tech, care au fluxul lor în scripts/firme.py):
bilanțuri (Ministerul Finanțelor), registru, activități autorizate și reprezentanți legali (ONRC, date deschise).
Datele merg direct în baza de date prin funcția edge firms-ingest (fără fișiere publice; autentificare prin tokenul
OIDC semnat de GitHub pentru workflow-ul firme-ro.yml). Agregarea se face pe disc (SQLite), ca să încapă în runner.
Pentru reprezentanți păstrăm doar numele și calitatea; data și locul nașterii devin un hash, ca să deosebim omonimele."""
import csv, datetime, hashlib, json, os, re, sqlite3, sys, time, unicodedata, urllib.parse, urllib.request

csv.field_size_limit(10**8)
SB = 'https://xubjpmanwcldkhkdzqfs.supabase.co'
PROXY = SB + '/functions/v1/seap-proxy?forceFunctionRegion=eu-central-1&u='
UA = {'User-Agent': 'GoTech-Insider/1.0 (+https://insider.gotech.world)'}
TMP = '/tmp/firme_ro'; os.makedirs(TMP, exist_ok=True)
THIS = datetime.date.today().year
YEARS = list(range(THIS - 6, THIS))
IT = ('582', '620', '621', '622', '629', '631', '611', '612', '613', '619', '261', '262', '263', '264', '268', '4651', '4652', '4741', '951')
BATCH = int(os.environ.get('BATCH', '800'))
LIMIT = int(os.environ.get('LIMIT', '0'))          # pentru test: câte firme să trimită (0 = toate)
SKIP = int(os.environ.get('SKIP', '0'))            # reluare: sare peste primele N firme deja trimise (ordinea e după CUI)
PAUSE = float(os.environ.get('PAUSE', '1.5'))      # secunde între loturi, ca baza să apuce să elibereze WAL-ul
if not os.environ.get('ACTIONS_ID_TOKEN_REQUEST_URL'): sys.exit('rulează doar în GitHub Actions cu permissions: id-token: write')


def oidc():
    u = os.environ['ACTIONS_ID_TOKEN_REQUEST_URL'] + '&audience=gotech-insider-firms'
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


def ckan(action, **q):
    return json.loads(op('https://data.gov.ro/api/3/action/%s?%s' % (action, urllib.parse.urlencode(q))).read())['result']


def download(url, name):
    p = os.path.join(TMP, name)
    if os.path.exists(p) and os.path.getsize(p) > 1000: return p
    with op(url) as r, open(p, 'wb') as f:
        while True:
            b = r.read(1 << 20)
            if not b: break
            f.write(b)
    print('descărcat', name, os.path.getsize(p) // 1024, 'KB', flush=True)
    return p


def call(action, payload):
    body = json.dumps(dict(payload, action=action), ensure_ascii=False).encode()
    for a in range(5):
        try:
            req = urllib.request.Request(SB + '/functions/v1/firms-ingest', data=body, method='POST',
                                         headers={'x-github-oidc': oidc(), 'Content-Type': 'application/json'})
            return json.loads(urllib.request.urlopen(req, timeout=300).read())
        except Exception as e:
            print('retry ingest', action, e, file=sys.stderr); time.sleep(15 * (a + 1))
    sys.exit('ingest eșuat: ' + action)


# ---------- 1. bilanțuri, pe disc ----------
KINDS = {'bl': r'bl_?bs_?sl_?an_?%d', 'uu': r'uu_?an_?%d', 'ir': r'ir_?(an_?)?%d'}


def bilant_urls(y):
    res = ckan('package_search', q='situatii financiare %d' % y, rows=20)
    pk = [p for p in res['results'] if str(y) in p['name']]
    pk.sort(key=lambda p: ('actualizat' in p['name'], p.get('metadata_modified', '')), reverse=True)
    out = {}
    for p in pk:
        for k, pat in KINDS.items():
            if k in out: continue
            c = [r for r in p['resources'] if r['url'].lower().endswith('.txt') and re.search(pat % y, (r['url'].rsplit('/', 1)[-1] + ' ' + (r.get('name') or '')).lower().replace(' ', '_'))]
            if c:
                c.sort(key=lambda r: ('actualizat' in (r.get('name') or '').lower(), r.get('last_modified') or r.get('created') or ''), reverse=True)
                out[k] = c[0]['url']
    return out


def num(v):
    v = (v or '').strip()
    if not v: return 0
    try: return int(float(v))
    except ValueError: return 0


F = ('ca', 'vt', 'ct', 'pn', 'pb', 'ang', 'dat', 'cap', 'act', 'cash', 'cs')
db = sqlite3.connect(os.path.join(TMP, 'b.db'))
db.execute('pragma journal_mode=off'); db.execute('pragma synchronous=off')
db.execute('create table if not exists b(cui text, y int, caen text, %s, primary key(cui, y))' % ', '.join(f + ' int' for f in F))
done_years = {r[0] for r in db.execute('select distinct y from b')}
for y in YEARS:
    if y in done_years: continue
    for k, u in bilant_urls(y).items():
        p = download(u, 'bilant_%d_%s.txt' % (y, k)); print('bilanț', y, k, flush=True)
        with open(p, encoding='latin-1', newline='') as fh:
            rd = csv.reader(fh); head = [h.strip().upper() for h in next(rd)]; ix = {h: i for i, h in enumerate(head)}
            rows = []
            for f in rd:
                if len(f) < len(head) - 1: continue
                g = lambda k: f[ix[k]] if k in ix and ix[k] < len(f) else ''
                cui = re.sub(r'\D', '', g('CUI'))
                if not cui: continue
                caen = re.sub(r'\D', '', g('CAEN')); caen = caen.zfill(4) if caen else ''
                d = (num(g('I13')), num(g('I14')), num(g('I15')), num(g('I18')) - num(g('I19')), num(g('I16')) - num(g('I17')),
                     num(g('I20')), num(g('I7')), num(g('I10')), num(g('I1')) + num(g('I2')), num(g('I5')), num(g('I11')))
                rows.append((cui, y, caen) + d)
                if len(rows) >= 50000: db.executemany('insert or replace into b values (%s)' % ','.join('?' * (3 + len(F))), rows); rows = []
            if rows: db.executemany('insert or replace into b values (%s)' % ','.join('?' * (3 + len(F))), rows)
        db.commit()
db.execute('create index if not exists b_cui on b(cui)')
# firmele cu activitate (cifră de afaceri sau angajați) în cel puțin un an, fără cele IT (au fluxul lor)
db.execute('drop table if exists k')
db.execute('''create table k as select cui, max(y) ly from b group by cui having sum(case when ca > 0 or ang > 0 then 1 else 0 end) > 0''')
db.execute('create index k_cui on k(cui)')
it_cuis = {c for c, caen in db.execute('select b.cui, b.caen from b join k on k.cui = b.cui and k.ly = b.y') if caen.startswith(IT)}
print('firme cu activitate:', db.execute('select count(*) from k').fetchone()[0], 'din care IT (sar peste):', len(it_cuis), flush=True)


# ---------- 2. ONRC ----------
def read_csv(path):
    raw = open(path, 'rb').read(200000); enc = 'utf-8-sig'
    try: raw.decode('utf-8')
    except UnicodeDecodeError: enc = 'cp1250'
    first = raw.decode(enc, 'replace').split('\n', 1)[0]; delim = max('^;,|\t', key=first.count)
    rd = csv.reader(open(path, encoding=enc, errors='replace', newline=''), delimiter=delim, quotechar='"')
    head = [h.strip().upper() for h in next(rd)]; print(os.path.basename(path), delim, head, flush=True)
    for f in rd: yield dict(zip(head, (x.strip() for x in f)))


res = ckan('package_search', fq='organization:onrc', sort='metadata_created desc', rows=12)['results']
od = nom = None
for p in res:
    R = {(r.get('name') or r['url'].rsplit('/', 1)[-1]).upper(): r['url'] for r in p['resources']}
    if not od and any('OD_FIRME' in k for k in R) and any('OD_REPREZENTANTI_LEGALI' in k for k in R): od = R; print('export ONRC:', p['title'])
    if not nom and any('N_CAEN' in k for k in R): nom = R
pick = lambda R, key: next((v for k, v in R.items() if key in k), None)
keep = {r[0] for r in db.execute('select cui from k')} - it_cuis
reg, regno = {}, {}
for r in read_csv(download(pick(od, 'OD_FIRME'), 'od_firme.csv')):
    cui = re.sub(r'\D', '', r.get('CUI', ''))
    if cui in keep:
        reg[cui] = {k: r.get(k, '') for k in ('DENUMIRE', 'COD_INMATRICULARE', 'DATA_INMATRICULARE', 'FORMA_JURIDICA', 'ADR_JUDET', 'ADR_LOCALITATE', 'ADR_DEN_STRADA', 'ADR_NR_STRADA', 'WEB')}
        regno[r.get('COD_INMATRICULARE', '').strip().upper()] = cui
print('în ONRC:', len(reg), flush=True)
stare_n = {}
if nom and pick(nom, 'N_STARE'):
    for r in read_csv(download(pick(nom, 'N_STARE'), 'n_stare.csv')):
        v = list(r.values()); stare_n[v[0]] = v[1] if len(v) > 1 else ''
stari = {}
if pick(od, 'OD_STARE'):
    for r in read_csv(download(pick(od, 'OD_STARE'), 'od_stare.csv')):
        c = regno.get((r.get('COD_INMATRICULARE') or '').strip().upper())
        if c: stari.setdefault(c, []).append(stare_n.get(r.get('COD', ''), r.get('COD', '')))
caen_name = {}
if nom and pick(nom, 'N_CAEN'):
    for r in read_csv(download(pick(nom, 'N_CAEN'), 'n_caen.csv')):
        k = [v for kk, v in r.items() if 'CLASA' in kk or kk in ('COD', 'COD_CAEN', 'CAEN')]
        d = [v for kk, v in r.items() if 'DEN' in kk]; ver = [v for kk, v in r.items() if 'VERSIUNE' in kk]
        if k and d and re.fullmatch(r'\d{4}', k[0]): caen_name[(ver[0] if ver else '', k[0])] = d[0]
vers = sorted({v for v, _ in caen_name}, key=lambda x: (len(x), x))


def caen_desc(code, year):
    order = (['3', '2'] if year >= 2025 else ['2', '3']) + [v for v in reversed(vers) if v not in ('2', '3')]
    for v in order:
        if (v, code) in caen_name: return caen_name[(v, code)]
    return ''


def col(r, *keys, avoid=()):
    for k in r:
        if all(x in k for x in keys) and not any(a in k for a in avoid): return k


c2, reps = {}, {}
for r in read_csv(download(pick(od, 'OD_CAEN_AUTORIZAT'), 'od_caen_autorizat.csv')):
    cui = regno.get((r.get(col(r, 'INMATRICULARE')) or '').strip().upper())
    if not cui: continue
    code = re.sub(r'\D', '', r.get(col(r, 'CAEN', avoid=('VER',))) or '')
    if len(code) != 4: continue
    lst = c2.setdefault(cui, [])
    if len(lst) < 60 and all(x[0] != code for x in lst): lst.append([code, caen_name.get((r.get(col(r, 'VER')) or '', code)) or caen_desc(code, THIS)])
for r in read_csv(download(pick(od, 'OD_REPREZENTANTI_LEGALI'), 'od_reprezentanti_legali.csv')):
    cui = regno.get((r.get(col(r, 'INMATRICULARE')) or '').strip().upper())
    if not cui: continue
    name = re.sub(r'\s+', ' ', r.get('PERSOANA_IMPUTERNICITA') or '').strip()
    if not name: continue
    born = [re.sub(r'\s+', ' ', (r.get(k) or '').strip().upper()) for k in ('DATA_NASTERE', 'LOCALITATE_NASTERE', 'JUDET_NASTERE', 'TARA_NASTERE')]
    pk = hashlib.sha256('|'.join([name.upper()] + born).encode()).hexdigest() if born[0] else ''
    lst = reps.setdefault(cui, [])
    if len(lst) < 30 and all(x[0] != name for x in lst): lst.append([name, (r.get('CALITATE') or '').strip().lower(), pk])
print('activități:', len(c2), 'reprezentanți pentru', len(reps), 'firme', flush=True)


def ascii(s):
    return unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()


LEGAL = r'\b(s\.?\s?r\.?\s?l\.?|s\.?\s?a\.?|s\.?\s?c\.?\s?s\.?|s\.?\s?n\.?\s?c\.?|ltd|gmbh|srl|sa|ifn|pfa|ii|if)\b'


def slugify(s):
    s = ascii(s); s = re.sub(LEGAL, ' ', s); s = re.sub(r'[^a-z0-9]+', '-', s).strip('-')
    return s[:60] or 'firma'


def web_of(r):
    w = re.sub(r'^(https?://)?', '', (r.get('WEB') or '').strip().lower()).split('/')[0].strip('. ')
    return ('https://' + w + '/') if re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,}', w or '') and 'gmail' not in w and 'yahoo' not in w else ''


# ---------- 3. trimitere în loturi ----------
t0 = os.environ.get('T0') or datetime.datetime.now(datetime.timezone.utc).isoformat()  # la reluare: ora primei rulări, ca finish să nu ascundă firmele deja trimise
skipped = 0
batch, sent, cur, fy = [], 0, None, {}


def flush_firm(c, fy):
    r = reg.get(c)
    if not r or not fy: return None
    name = (r.get('DENUMIRE') or '').strip()
    if not name: return None
    ly = max(fy); caen = fy[ly].pop('caen', '')
    for y in fy: fy[y].pop('caen', None)
    adr = ', '.join(x for x in [r.get('ADR_DEN_STRADA', ''), r.get('ADR_NR_STRADA', ''), r.get('ADR_LOCALITATE', ''), r.get('ADR_JUDET', '')] if x)
    row = {'cui': c, 's': slugify(name), 'n': name, 'caen': caen, 'cd': caen_desc(caen, ly), 'cy': ly,
           'jud': (r.get('ADR_JUDET') or '').strip(), 'loc': (r.get('ADR_LOCALITATE') or '').strip(), 'adr': adr,
           'reg': r.get('COD_INMATRICULARE', ''), 'rd': r.get('DATA_INMATRICULARE', ''), 'fj': r.get('FORMA_JURIDICA', ''),
           'onrc': ', '.join(dict.fromkeys(x for x in stari.get(c, []) if x)), 'web': web_of(r),
           'fin': {str(y): {k: v for k, v in d.items() if v} for y, d in sorted(fy.items())}}
    if c in c2: row['c2'] = c2[c]
    if c in reps: row['r'] = reps[c]
    return row


q = db.execute('select b.* from b join k on k.cui = b.cui order by b.cui, b.y')
for rec in q:
    c, y, caen = rec[0], rec[1], rec[2]
    if c in it_cuis or c not in reg: continue
    if c != cur:
        if cur is not None:
            row = flush_firm(cur, fy)
            if row:
                if skipped < SKIP: skipped += 1
                else: batch.append(row)
        cur, fy = c, {}
    fy[y] = dict(zip(F, rec[3:]), caen=caen)
    if len(batch) >= BATCH:
        out = call('upsert', {'rows': batch}); sent += len(batch); batch = []
        time.sleep(PAUSE)
        if sent % (BATCH * 25) == 0: print('trimise', sent, out, flush=True)
        if LIMIT and sent >= LIMIT: break
if cur is not None and not (LIMIT and sent >= LIMIT):
    row = flush_firm(cur, fy)
    if row: batch.append(row)
if batch: call('upsert', {'rows': batch}); sent += len(batch)
print('trimise total', sent, flush=True)
if not LIMIT: print('final', call('finish', {'t0': t0}))
print('gata')
