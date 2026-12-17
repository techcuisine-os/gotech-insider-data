"""Preia seturile oficiale SEAP publicate de ADR pe data.gov.ro, păstrează achizițiile IT
și scrie JSON-uri compacte în data/seap/, pe care baza de date le importă."""
import json, os, re, sys, zipfile, hashlib, datetime, urllib.request, urllib.parse
import xml.etree.ElementTree as ET
import openpyxl
import unicodedata

SINCE = os.environ.get('SEAP_SINCE', '2025-10-01')
YEARS = [int(SINCE[:4])] + list(range(int(SINCE[:4]) + 1, datetime.date.today().year + 1))
IT = ('72', '48', '302', '324', '642')
MIN_DIRECT = float(os.environ.get('SEAP_MIN_DIRECT', '20000'))
OUT = 'data/seap'
UA = {'User-Agent': 'GoTech-Insider-SEAP/1.0 (+https://insider.gotech.world)'}
os.makedirs(OUT, exist_ok=True)
os.makedirs('/tmp/seap', exist_ok=True)


PROXY = os.environ.get('SEAP_PROXY', 'https://xubjpmanwcldkhkdzqfs.supabase.co/functions/v1/seap-proxy?forceFunctionRegion=eu-central-1&u=')


def get(url, path=None):
    if PROXY and url.startswith('https://data.gov.ro/'):
        url = PROXY + urllib.parse.quote(url, safe='')
    req = urllib.request.Request(url, headers=UA)
    import time
    for a in range(8):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                if path is None:
                    return r.read()
                with open(path, 'wb') as f:
                    while True:
                        b = r.read(1 << 20)
                        if not b:
                            break
                        f.write(b)
                return path
        except Exception as e:
            print('retry', url, e, file=sys.stderr)
            time.sleep(min(30 * (a + 1), 120))
    raise RuntimeError('download failed ' + url)


def rows_xlsx(path):
    wb = openpyxl.load_workbook(open(path, 'rb'), read_only=True)
    ws = wb.worksheets[0]
    for r in ws.iter_rows(values_only=True):
        yield ['' if v is None else str(v).strip() for v in r]


NS = {'table': 'urn:oasis:names:tc:opendocument:xmlns:table:1.0',
      'office': 'urn:oasis:names:tc:opendocument:xmlns:office:1.0',
      'text': 'urn:oasis:names:tc:opendocument:xmlns:text:1.0'}
T = '{%s}' % NS['table']
O = '{%s}' % NS['office']


def rows_ods(path):
    z = zipfile.ZipFile(path)
    first = None
    with z.open('content.xml') as fh:
        for ev, el in ET.iterparse(fh, events=('start', 'end')):
            if ev == 'start' and el.tag == T + 'table':
                first = el.get(T + 'name') if first is None else first
                if el.get(T + 'name') != first:
                    return
            if ev == 'end' and el.tag == T + 'table-row':
                out = []
                for c in el:
                    if c.tag not in (T + 'table-cell', T + 'covered-table-cell'):
                        continue
                    n = int(c.get(T + 'number-columns-repeated', '1'))
                    v = c.get(O + 'date-value') or c.get(O + 'value')
                    if v is None:
                        v = '\n'.join(''.join(p.itertext()) for p in c)
                    out.extend([v.strip()] * min(n, 60))
                while out and out[-1] == '':
                    out.pop()
                el.clear()
                if out:
                    yield out


def rows(path):
    with open(path, 'rb') as f:
        head = f.read(4096)
    if b'mimetypeapplication/vnd.oasis.opendocument' in head:
        return rows_ods(path)
    if head[:4] == b'\xd0\xcf\x11\xe0':
        return rows_xls(path)
    if not head.startswith(b'PK'):
        raise ValueError('fișier nevalid: ' + repr(head[:80]))
    return rows_xlsx(path)


def rows_xls(path):
    import xlrd
    ws = xlrd.open_workbook(path, on_demand=True).sheet_by_index(0)
    for i in range(ws.nrows):
        yield ['' if v is None else str(v).strip() for v in ws.row_values(i)]


def table(path):
    it = rows(path)
    hdr = next(it)
    # numele de coloane se repetă (ex. „Data publicare” apare de două ori)
    seen = {}
    keys = []
    for h in hdr:
        h = plain(h)
        seen[h] = seen.get(h, 0) + 1
        keys.append(h if seen[h] == 1 else f'{h}#{seen[h]}')
    for r in it:
        yield dict(zip(keys, r))


def digits(x):
    return re.sub(r'\D', '', x or '')


def day(x):
    m = re.match(r'(\d{4}-\d{2}-\d{2})', x or '')
    if m:
        return m.group(1)
    m = re.match(r'(\d{2})[./](\d{2})[./](\d{4})', x or '')
    return f'{m.group(3)}-{m.group(2)}-{m.group(1)}' if m else None


def num(x):
    try:
        return round(float(str(x).replace(' ', '').replace(',', '.')), 2)
    except Exception:
        return None


def cpv(x):
    return re.sub(r'\D', '', (x or '').split('-')[0])[:8]


def is_it(code):
    return code.startswith(IT)


def label(x):
    return re.sub(r'\s*\(Rev\.\s*2\)\s*$', '', x or '').strip()


def pick(r, *names):
    for n in names:
        for k, v in r.items():
            if k.lower().startswith(n.lower()) and v != '':
                return v
    return ''


def plain(s):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFD', s) if not unicodedata.combining(c)).split())


def classify(name):
    key = plain(name).lower()
    m = re.search(r'\bt\s*([1-4]|iv|iii|ii|i)\b', key)
    if not m:
        return None, ''
    quarter = {'1': 'I', '2': 'II', '3': 'III', '4': 'IV'}.get(m[1], m[1].upper())
    for prefix, kind in [('contracte ', 'contracte'), ('achizitii directe ', 'directe'),
                         ('anunturi de initiere ', 'initiere'), ('anunturi de intiere ', 'initiere')]:
        if key.startswith(prefix):
            return kind, quarter
    return None, ''


# 1. lista resurselor oficiale
res = []
failed = False
for y in YEARS:
    try:
        meta = json.loads(get(f'https://data.gov.ro/api/3/action/package_show?id=achizitii-publice-{y}'))
    except Exception as e:
        print('no dataset', y, e)
        failed = True
        continue
    for r in meta['result']['resources']:
        n = r['name']
        kind, q = classify(n)
        if not kind:
            continue
        res.append({'kind': kind, 'name': n, 'id': r['id'], 'url': r['url'], 'year': y,
                    'q': q, 'modified': r.get('last_modified') or r.get('metadata_modified'),
                    'dataset': f'https://data.gov.ro/dataset/achizitii-publice-{y}'})

QN = {'I': 1, 'II': 2, 'III': 3, 'IV': 4, '': 0}
since_q = (int(SINCE[:4]), (int(SINCE[5:7]) - 1) // 3 + 1)
for r in res: print('resursa', r['year'], r['q'], r['kind'], r['name'])
res = [r for r in res if (r['year'], QN[r['q']]) >= since_q or r['kind'] == 'initiere']
state_p = f'{OUT}/state.json'
state = json.load(open(state_p)) if os.path.exists(state_p) else {}
if failed or not res:
    sys.exit('data.gov.ro nu a răspuns; reîncercăm la următoarea rulare')
changed = [r for r in res if r['kind'] != 'initiere' and (r['id'] not in state or state[r['id']] != r['modified'])]
if not changed and not os.environ.get('SEAP_FORCE'):
    print('nimic nou')
    sys.exit(0)

# 2. titluri din anunțurile de inițiere (contractele nu au titlu propriu)
titles = {}
for r in [x for x in res if x['kind'] == 'initiere']:
    p = get(r['url'], f"/tmp/seap/{r['id']}")
    try:
        rows_it = list(table(p))
    except Exception as e:
        print('sar peste', r['name'], e)
        continue
    for row in rows_it:
        nr = pick(row, 'Numar anunt initiere')
        t = pick(row, 'Denumire procedura')
        if nr and t and is_it(cpv(pick(row, 'Cod CPV'))):
            titles[nr] = t[:300]
    os.remove(p)
    print('initiere', r['name'], len(titles))

# 3. contracte și achiziții directe IT
index = []
for r in [x for x in res if x['kind'] != 'initiere']:
    fn = f"{r['kind']}-{r['year']}-T{r['q'] or 'X'}-{r['id'][:8]}.json"
    if r not in changed and os.path.exists(f'{OUT}/{fn}') and not os.environ.get('SEAP_FORCE'):
        index.append(json.load(open(f'{OUT}/{fn}.meta')))
        continue
    p = get(r['url'], f"/tmp/seap/{r['id']}")
    out, seen_rows, total = {}, 0, 0
    for row in table(p):
        total += 1
        code = cpv(pick(row, 'Cod CPV'))
        if not is_it(code):
            continue
        if r['kind'] == 'contracte':
            pub = day(pick(row, 'Data publicare#2', 'Data publicare'))
            if not pub or pub < SINCE:
                continue
            nr_at = pick(row, 'Numar anunt atribuire')
            key = 'SEAP:' + '/'.join([nr_at, pick(row, 'Numar lot') or '1', pick(row, 'Numar contract')[:40]])
            nr_in = pick(row, 'Numar anunt initiere')
            o = out.get(key)
            w, wid = pick(row, 'Ofertant castigator'), digits(pick(row, 'CUI ofertant'))
            if o:
                if w and w not in o['w']:
                    o['w'].append(w)
                    o['wi'].append(wid)
                continue
            out[key] = {'id': key, 'k': 'atribuire', 't': titles.get(nr_in) or label(pick(row, 'Denumire CPV')),
                        'c': code, 'cl': label(pick(row, 'Denumire CPV')), 'b': pick(row, 'Autoritate contractanta'),
                        'bi': digits(pick(row, 'CUI autoritate')), 'w': [w] if w else [], 'wi': [wid] if w else [],
                        'v': num(pick(row, 'Valoare contract')), 'p': pub, 'd': day(pick(row, 'Data contract')),
                        'n': nr_at, 'pr': pick(row, 'Tip procedura'), 'u': r['dataset']}
        else:
            pub = day(pick(row, 'Data publicare'))
            v = num(pick(row, 'Valoare achizitie'))
            if not pub or pub < SINCE or (v or 0) < MIN_DIRECT:
                continue
            nr = pick(row, 'Numar achizitie directa')
            w = pick(row, 'Ofertant castigator')
            out['SEAP:' + nr] = {'id': 'SEAP:' + nr, 'k': 'directa', 't': pick(row, 'Denumire achizitie')[:300] or label(pick(row, 'Denumire CPV')),
                                 'c': code, 'cl': label(pick(row, 'Denumire CPV')), 'b': pick(row, 'Autoritate contractanta'),
                                 'bi': digits(pick(row, 'CUI autoritate')), 'w': [w] if w else [], 'wi': [digits(pick(row, 'CUI ofertant'))] if w else [],
                                 'v': v, 'p': pub, 'd': day(pick(row, 'Data finalizare')), 'n': nr, 'pr': 'Achizitie directa', 'u': r['dataset']}
    os.remove(p)
    if not out or 'SEAP:' in out or any(k.startswith('SEAP:/') for k in out):
        sys.exit(f"::error::SEAP {r['name']}: extragere fără date sau identificator lipsă. Verifică formatul.")
    data = list(out.values())
    body = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    open(f'{OUT}/{fn}', 'w').write(body)
    meta = {'file': fn, 'kind': r['kind'], 'source': r['name'], 'modified': r['modified'], 'rows': len(data),
            'scanned': total, 'sha': hashlib.sha1(body.encode()).hexdigest()[:12]}
    json.dump(meta, open(f'{OUT}/{fn}.meta', 'w'))
    index.append(meta)
    state[r['id']] = r['modified']
    print(r['name'], 'scanate', total, 'IT păstrate', len(data), round(len(body) / 1e6, 1), 'MB')

json.dump(state, open(state_p, 'w'), indent=1)
json.dump({'updated': datetime.datetime.utcnow().isoformat(timespec='seconds') + 'Z', 'since': SINCE, 'files': index},
          open(f'{OUT}/index.json', 'w'), ensure_ascii=False, indent=1)
