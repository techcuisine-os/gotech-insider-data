"""Firmele IT și tech din România: bilanțuri (Ministerul Finanțelor), registru (ONRC), stare fiscală (ANAF)
și site-ul oficial (verificat prin CUI-ul afișat pe site). Scrie JSON-uri compacte în data/firme/,
pe care baza de date le importă cu firms_sync()."""
import csv, io, json, os, re, sys, time, hashlib, datetime, unicodedata, urllib.request, urllib.parse, ssl, socket
from concurrent.futures import ThreadPoolExecutor

csv.field_size_limit(10**8)
PROXY = 'https://xubjpmanwcldkhkdzqfs.supabase.co/functions/v1/seap-proxy?forceFunctionRegion=eu-central-1&u='
UA = {'User-Agent': 'GoTech-Insider/1.0 (+https://insider.gotech.world)'}
OUT = 'data/firme'; TMP = '/tmp/firme'
os.makedirs(OUT, exist_ok=True); os.makedirs(TMP, exist_ok=True)
THIS = datetime.date.today().year
YEARS = list(range(THIS - 6, THIS))           # ultimii 6 ani de bilanț (anul curent nu are încă)
IT = ('582', '620', '621', '622', '629', '631', '611', '612', '613', '619', '261', '262', '263', '264', '268', '4651', '4652', '4741', '951')


def op(url, timeout=300):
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
    if os.path.exists(p) and os.path.getsize(p) > 1000:
        return p
    with op(url, 600) as r, open(p, 'wb') as f:
        while True:
            b = r.read(1 << 20)
            if not b: break
            f.write(b)
    print('downloaded', name, os.path.getsize(p) // 1024, 'KB')
    return p


# ---------- 1. bilanțuri ----------
KINDS = {'bl': r'bl_?bs_?sl_?an_?%d', 'uu': r'uu_?an_?%d', 'ir': r'ir_?(an_?)?%d'}


def bilant_urls(y):
    """Pentru anul y: bilanțurile lungi/scurte (BL_BS_SL), cele prescurtate (UU, microîntreprinderi) și IFRS (IR).
    Dacă există un set „actualizat”, îl preferăm."""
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


def rows_bilant(path):
    with open(path, encoding='latin-1', newline='') as fh:
        rd = csv.reader(fh)
        head = [h.strip().upper() for h in next(rd)]
        ix = {h: i for i, h in enumerate(head)}
        for f in rd:
            if len(f) < len(head) - 1: continue
            g = lambda k: f[ix[k]] if k in ix and ix[k] < len(f) else ''
            cui = re.sub(r'\D', '', g('CUI'))
            if not cui: continue
            caen = re.sub(r'\D', '', g('CAEN'))
            caen = caen.zfill(4) if caen else ''   # în fișiere codul pierde uneori zeroul din față (0620 apare ca 620)
            yield cui, caen, {
                'ca': num(g('I13')), 'vt': num(g('I14')), 'ct': num(g('I15')),
                'pn': num(g('I18')) - num(g('I19')), 'pb': num(g('I16')) - num(g('I17')),
                'ang': num(g('I20')), 'dat': num(g('I7')), 'cap': num(g('I10')),
                'act': num(g('I1')) + num(g('I2')), 'cash': num(g('I5')), 'cs': num(g('I11'))}


files = {}
for y in YEARS:
    for k, u in bilant_urls(y).items():
        files.setdefault(y, []).append(download(u, 'bilant_%d_%s.txt' % (y, k)))
        print('bilanț', y, k, u)

S = {}
def all_rows(y):
    for p in files[y]:
        yield from rows_bilant(p)


for y in files:
    for cui, caen, d in all_rows(y):
        if caen.startswith(IT) and (d['ca'] > 0 or d['ang'] > 0):
            S.setdefault(cui, {})
print('firme IT/tech cu activitate:', len(S))
for y in files:
    for cui, caen, d in all_rows(y):
        if cui in S:
            d['caen'] = caen; S[cui][y] = d
# păstrăm doar firmele care, în ultimul an raportat, au încă activitatea principală în IT și tech
S = {c: fy for c, fy in S.items() if fy and fy[max(fy)].get('caen', '').startswith(IT)}
print('firme IT/tech după ultimul an raportat:', len(S))

# ---------- 2. ONRC ----------
def latest_onrc():
    res = ckan('package_search', fq='organization:onrc', sort='metadata_created desc', rows=12)
    firme = nom = None
    for p in res['results']:
        R = {(r.get('name') or r['url'].rsplit('/', 1)[-1]).upper(): r['url'] for r in p['resources']}
        if not firme and any('OD_FIRME' in k for k in R): firme = R
        if not nom and any('N_CAEN' in k for k in R): nom = R
    return firme, nom


def pick(R, key):
    for k, v in R.items():
        if key in k: return v


def read_csv(path):
    raw = open(path, 'rb').read(200000)
    enc = 'utf-8-sig'
    try: raw.decode('utf-8')
    except UnicodeDecodeError: enc = 'cp1250'
    first = raw.decode(enc, 'replace').split('\n', 1)[0]
    delim = max('^;,|\t', key=first.count)
    fh = open(path, encoding=enc, errors='replace', newline='')
    rd = csv.reader(fh, delimiter=delim, quotechar='"')
    head = [h.strip().upper() for h in next(rd)]
    print(os.path.basename(path), delim, head)
    for f in rd:
        yield dict(zip(head, (x.strip() for x in f)))


firme, nom = latest_onrc()
print('ONRC', firme and list(firme), nom and list(nom))
reg = {}
if firme:
    for r in read_csv(download(pick(firme, 'OD_FIRME'), 'od_firme.csv')):
        cui = re.sub(r'\D', '', r.get('CUI', ''))
        if cui in S:
            reg[cui] = r
    print('găsite în ONRC:', len(reg))
    stare_n = {}
    if nom and pick(nom, 'N_STARE'):
        for r in read_csv(download(pick(nom, 'N_STARE'), 'n_stare.csv')):
            vals = list(r.values()); stare_n[vals[0]] = vals[1] if len(vals) > 1 else ''
    regno = {r.get('COD_INMATRICULARE'): c for c, r in reg.items()}
    stari = {}
    if pick(firme, 'OD_STARE'):
        for r in read_csv(download(pick(firme, 'OD_STARE'), 'od_stare.csv')):
            c = regno.get(r.get('COD_INMATRICULARE'))
            if c: stari.setdefault(c, []).append(stare_n.get(r.get('COD', ''), r.get('COD', '')))
    for c, v in stari.items(): reg[c]['_STARE'] = ', '.join(dict.fromkeys(x for x in v if x))

caen_name = {}
if nom and pick(nom, 'N_CAEN'):
    for r in read_csv(download(pick(nom, 'N_CAEN'), 'n_caen.csv')):
        k = [v for kk, v in r.items() if 'CLASA' in kk or kk in ('COD', 'COD_CAEN', 'CAEN')]
        d = [v for kk, v in r.items() if 'DEN' in kk]
        ver = [v for kk, v in r.items() if 'VERSIUNE' in kk]
        if k and d and re.fullmatch(r'\d{4}', k[0]):
            caen_name[(ver[0] if ver else '', k[0])] = d[0]
vers = sorted({v for v, _ in caen_name}, key=lambda x: (len(x), x))
print('versiuni CAEN:', vers, 'coduri:', len(caen_name))


def caen_desc(code, year):
    # N_VERSIUNE_CAEN: 2 = CAEN Rev. 2, 3 = CAEN Rev. 3 (bilanțurile din 2025 încolo); versiunile vechi doar ca rezervă
    order = (['3', '2'] if year >= 2025 else ['2', '3']) + [v for v in reversed(vers) if v not in ('2', '3')]
    for v in order:
        if (v, code) in caen_name: return caen_name[(v, code)]
    return ''

# ---------- 3. ANAF ----------
anaf_cache_p = os.path.join(OUT, 'anaf.json')
anaf = json.load(open(anaf_cache_p)) if os.path.exists(anaf_cache_p) else {}
today = datetime.date.today().isoformat()
todo = [c for c in S if (anaf.get(c) or {}).get('d', '') < (datetime.date.today() - datetime.timedelta(days=25)).isoformat()]
todo = todo[:int(os.environ.get('ANAF_MAX', '30000'))]
print('ANAF de verificat:', len(todo))
ok_anaf = True
for i in range(0, len(todo), 100):
    batch = todo[i:i + 100]
    body = json.dumps([{'cui': int(c), 'data': today} for c in batch]).encode()
    d = None
    for a in range(6):
        try:
            req = urllib.request.Request('https://webservicesp.anaf.ro/api/PlatitorTvaRest/v9/tva', data=body, headers={**UA, 'Content-Type': 'application/json'})
            d = json.loads(urllib.request.urlopen(req, timeout=60).read()); break
        except Exception as e:
            print('ANAF reîncerc', i, e); time.sleep(30 * (a + 1))
    if d is None:
        ok_anaf = False; print('ANAF indisponibil, continuăm la următoarea rulare'); break
    for x in d.get('found', []):
        g = x.get('date_generale', {})
        anaf[str(g.get('cui'))] = {'d': today, 'tva': bool((x.get('inregistrare_scop_Tva') or {}).get('scpTVA')),
            'inactiv': bool((x.get('stare_inactiv') or {}).get('statusInactivi')),
            'stare': g.get('stare_inregistrare', ''), 'radiat': (x.get('stare_inactiv') or {}).get('dataRadiere', '') or '',
            'adr': (x.get('adresa_sediu_social') or {}).get('sdenumire_Localitate', ''), 'jud': (x.get('adresa_sediu_social') or {}).get('sdenumire_Judet', ''),
            'den': g.get('denumire', ''), 'reg': g.get('nrRegCom', ''), 'fj': g.get('forma_juridica', ''), 'dinr': g.get('data_inregistrare', '')}
    for c in d.get('notFound', []):
        anaf[str(c)] = {'d': today, 'nf': 1}
    time.sleep(1.1)
json.dump(anaf, open(anaf_cache_p, 'w'), separators=(',', ':'), sort_keys=True)
print('ANAF ok:', ok_anaf, len(anaf))

# ---------- 4. site-ul oficial ----------
web_p = os.path.join(OUT, 'website.json')
web = json.load(open(web_p)) if os.path.exists(web_p) else {}
LEGAL = r'\b(s\.?\s?r\.?\s?l\.?|s\.?\s?a\.?|s\.?\s?c\.?\s?s\.?|s\.?\s?n\.?\s?c\.?|ltd|gmbh|srl|sa|ifn|pfa|ii|if|romania|ro|com|grup|group|the)\b'


def ascii(s):
    return unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()


GENERIC = r'\b(software|solutions?|solutii|consulting|consult|systems?|sisteme|services?|servicii|technologies|technology|tehnologii|tech|it|digital|media|international|internat|impex|trading|com|prod|serv|expert|development|dev|labs?|studio|net|web|data|online|smart|soft|info|computers?|electronics?|electronic|telecom|engineering|inginerie)\b'
TLDS = ('ro', 'com', 'eu', 'io', 'net', 'tech', 'co', 'dev', 'ai', 'app')


def cands(name):
    n = ascii(name).replace('&', ' and ').replace('+', ' plus ')
    n = re.sub(r'\.(ro|com|net|eu|io)\b', ' ', n)
    n = re.sub(LEGAL, ' ', n)
    w = [x for x in re.split(r'[^a-z0-9]+', n) if x]
    if not w: return []
    core = [x for x in re.split(r'[^a-z0-9]+', re.sub(GENERIC, ' ', ' '.join(w))) if x]
    v = [''.join(w), '-'.join(w)]
    if core and core != w: v += [''.join(core), '-'.join(core)]
    if len(w) > 1 and len(w[0]) >= 4: v.append(w[0])
    if len(w) > 2: v += [''.join(w[:2]), '-'.join(w[:2])]
    if core and len(core[0]) >= 4: v.append(core[0])
    base = [b for b in dict.fromkeys(v) if 3 <= len(b) <= 40]
    # .ro și .com pentru toate variantele; celelalte extensii doar pentru numele întreg, ca să nu explodeze numărul de verificări
    return list(dict.fromkeys(['%s.%s' % (b, t) for b in base for t in ('ro', 'com')] + ['%s.%s' % (b, t) for b in base[:2] for t in TLDS[2:]]))


CTX = ssl.create_default_context(); CTX.check_hostname = False; CTX.verify_mode = ssl.CERT_NONE


def fetch(u):
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0 (compatible; GoTechInsiderBot/1.0; +https://insider.gotech.world)'}), timeout=8, context=CTX)
        return r.geturl(), r.read(800000).decode('utf-8', 'ignore')
    except Exception:
        return None, ''


def has_cui(html, cui):
    t = re.sub(r'<[^>]+>', ' ', html)
    t = re.sub(r'(?<=\d)[\s.]+(?=\d)', '', t)
    return re.search(r'(?<!\d)(RO)?%s(?!\d)' % cui, t, re.I) is not None


# CUI-ul apare de obicei în subsol, la contact sau în paginile legale (termeni, confidențialitate, GDPR, cookies)
PATHS = ('contact', 'contact/', 'contact-us', 'contacte', 'despre-noi', 'despre', 'about', 'about-us', 'en/contact', 'ro/contact',
         'termeni-si-conditii', 'termeni-si-conditii/', 'termeni', 'politica-de-confidentialitate', 'politica-de-confidentialitate/',
         'politica-cookies', 'privacy-policy', 'terms', 'terms-and-conditions', 'legal', 'impressum', 'gdpr')
LEGAL_LINK = re.compile(r'href=["\']([^"\'#]+)["\'][^>]*>(?:\s*<[^>]+>)*\s*[^<]{0,60}?(contact|despre|about|termeni|terms|condi|confiden|privacy|gdpr|cookie|legal|impressum|anpc|date firm|date de identificare)', re.I)


def site_has_cui(fin, html, cui):
    if has_cui(html, cui): return True
    host = urllib.parse.urlparse(fin).netloc
    links = [urllib.parse.urljoin(fin, m.group(1)) for m in LEGAL_LINK.finditer(html)]
    tried = set()
    for u in [x for x in links if urllib.parse.urlparse(x).netloc == host][:8] + [urllib.parse.urljoin(fin, p) for p in PATHS]:
        if u in tried: continue
        tried.add(u)
        _, h2 = fetch(u)
        if h2 and has_cui(h2, cui): return True
        if len(tried) >= 16: break
    return False


def find_site(cui, name):
    # o adresă stricată de pe un site (ex. linkuri malformate) nu trebuie să oprească toată rularea
    try:
        return _find_site(cui, name)
    except Exception as e:
        print('eroare site', cui, str(e)[:80], file=sys.stderr)
        return ''


def _find_site(cui, name):
    for host in cands(name):
        try: socket.getaddrinfo(host, 443)
        except Exception: continue
        for u in ('https://' + host + '/', 'https://www.' + host + '/', 'http://' + host + '/'):
            fin, html = fetch(u)
            if not html: continue
            if site_has_cui(fin, html, cui): return fin
            break
    return ''


def nm(c):
    r = reg.get(c) or {}
    return r.get('DENUMIRE') or (anaf.get(c) or {}).get('den') or ''


def last(c):
    ys = sorted(S[c]); return S[c][ys[-1]] if ys else {}


def onrc_web(c):
    w = ((reg.get(c) or {}).get('WEB') or '').strip().lower()
    w = re.sub(r'^(https?://)?', '', w).split('/')[0].strip('. ')
    return ('https://' + w + '/') if re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,}', w or '') and 'gmail' not in w and 'yahoo' not in w else ''


for c in S:
    w = onrc_web(c)
    if w: web[c] = {'d': today, 'u': w, 'src': 'onrc'}
# toate firmele active cu cifră de afaceri; WEB_RECHECK=1 caută din nou și la cele negăsite cu metoda veche (v<2)
RECHECK = os.environ.get('WEB_RECHECK') == '1'
cutoff = (datetime.date.today() - datetime.timedelta(days=60)).isoformat()
def due(c):
    e = web.get(c) or {}
    if e.get('src') == 'onrc' or e.get('u') or last(c).get('ca', 0) <= 0: return False
    return (RECHECK and e.get('v', 1) < 2) or e.get('d', '') < cutoff
todo = [c for c in S if due(c)]
todo.sort(key=lambda c: (c in web, -last(c).get('ca', 0)))   # întâi cele niciodată verificate, apoi după cifra de afaceri
todo = todo[:int(os.environ.get('WEB_MAX', '6000'))]
BUDGET = int(os.environ.get('WEB_SECONDS', '12600'))          # se oprește la timp ca jobul să salveze; rularea următoare continuă
print('site-uri de căutat:', len(todo))
socket.setdefaulttimeout(8)
t0 = time.time(); done = 0
for i in range(0, len(todo), 2000):
    if time.time() - t0 > BUDGET: break
    chunk = todo[i:i + 2000]
    with ThreadPoolExecutor(96) as ex:
        for c, u in zip(chunk, ex.map(lambda c: find_site(c, nm(c)), chunk)):
            web[c] = {'d': today, 'u': u, 'v': 2}
    done += len(chunk)
    json.dump(web, open(web_p, 'w'), separators=(',', ':'), sort_keys=True)
    print('verificate', done, 'găsite total', sum(1 for v in web.values() if v.get('u')), int(time.time() - t0), 's', flush=True)

# ---------- 5. ieșire ----------
def slugify(s):
    s = ascii(s); s = re.sub(LEGAL, ' ', s); s = re.sub(r'[^a-z0-9]+', '-', s).strip('-')
    return s[:60] or 'firma'


out = []
for c, fy in S.items():
    if not fy: continue
    r = reg.get(c) or {}; a = anaf.get(c) or {}
    name = (r.get('DENUMIRE') or a.get('den') or '').strip()
    if not name: continue
    ly = max(fy); caen = fy[ly].get('caen', '')
    adr = ', '.join(x for x in [r.get('ADR_DEN_STRADA', ''), r.get('ADR_NR_STRADA', ''), r.get('ADR_LOCALITATE', ''), r.get('ADR_JUDET', '')] if x)
    out.append({'cui': c, 's': slugify(name), 'n': name, 'caen': caen, 'cd': caen_desc(caen, ly), 'cy': ly,
        'jud': (r.get('ADR_JUDET') or a.get('jud') or '').strip(), 'loc': (r.get('ADR_LOCALITATE') or a.get('adr') or '').strip(), 'adr': adr,
        'reg': r.get('COD_INMATRICULARE') or a.get('reg', ''), 'rd': r.get('DATA_INMATRICULARE') or a.get('dinr', ''),
        'fj': r.get('FORMA_JURIDICA') or a.get('fj', ''), 'onrc': r.get('_STARE', ''),
        'anaf': {k: a[k] for k in ('tva', 'inactiv', 'stare', 'radiat', 'd', 'nf') if k in a},
        'web': (web.get(c) or {}).get('u', ''), 'ws': (web.get(c) or {}).get('src', 'cui' if (web.get(c) or {}).get('u') else ''),
        'fin': {str(y): {k: v for k, v in d.items() if k != 'caen' and v} for y, d in sorted(fy.items())}})
out.sort(key=lambda x: x['cui'])
print('firme în ieșire:', len(out))
for f in os.listdir(OUT):
    if f.startswith('part-'): os.remove(os.path.join(OUT, f))
idx = []
for i in range(0, len(out), 2500):
    b = json.dumps(out[i:i + 2500], ensure_ascii=False, separators=(',', ':')).encode()
    fn = 'part-%03d.json' % (i // 2500)
    open(os.path.join(OUT, fn), 'wb').write(b)
    idx.append({'file': fn, 'sha': hashlib.sha1(b).hexdigest()[:12], 'rows': len(out[i:i + 2500])})
json.dump({'generated': today, 'years': sorted(files), 'files': idx}, open(os.path.join(OUT, 'index.json'), 'w'), indent=1)
