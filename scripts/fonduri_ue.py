"""Fonduri europene pe pagina firmei: listele de proiecte contractate publicate de Ministerul Fondurilor Europene
pe data.gov.ro (setul proiecte-contractate), câte un fișier XLSX pe program (POC, POR, POCU, POIM, POAT...).
Pentru fiecare program ia cel mai nou fișier, citește proiectele și le trimite la firms-ingest (acțiunea eu_upsert).
Legătura cu firma (după numele normalizat + județ) se face în baza de date (firms_eu_upsert)."""
import datetime, io, json, os, re, sys, time, unicodedata, urllib.parse, urllib.request
import openpyxl

SB = 'https://xubjpmanwcldkhkdzqfs.supabase.co'
PROXY = SB + '/functions/v1/seap-proxy?forceFunctionRegion=eu-central-1&u='
UA = {'User-Agent': 'GoTech-Insider/1.0 (+https://insider.gotech.world)'}
if not os.environ.get('ACTIONS_ID_TOKEN_REQUEST_URL'): sys.exit('rulează doar în GitHub Actions cu permissions: id-token: write')


def oidc():
    u = os.environ['ACTIONS_ID_TOKEN_REQUEST_URL'] + '&audience=gotech-insider-firms'
    r = urllib.request.Request(u, headers={'Authorization': 'bearer ' + os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']})
    return json.loads(urllib.request.urlopen(r, timeout=30).read())['value']


def get(url):
    for a in range(6):
        try:
            return urllib.request.urlopen(urllib.request.Request(PROXY + urllib.parse.quote(url, safe=''), headers=UA), timeout=600).read()
        except Exception as e:
            print('retry', url[-80:], e, flush=True); time.sleep(20 * (a + 1))
    raise RuntimeError('download failed ' + url)


def call(rows):
    body = json.dumps({'action': 'eu_upsert', 'rows': rows}, ensure_ascii=False, default=str).encode()
    for a in range(6):
        try:
            req = urllib.request.Request(SB + '/functions/v1/firms-ingest', data=body, method='POST',
                                         headers={'x-github-oidc': oidc(), 'Content-Type': 'application/json'})
            return json.loads(urllib.request.urlopen(req, timeout=300).read())
        except Exception as e:
            print('retry ingest', e, flush=True); time.sleep(15 * (a + 1))
    sys.exit('ingest eșuat')


def ascii(s):
    return unicodedata.normalize('NFKD', str(s or '')).encode('ascii', 'ignore').decode().lower()


LEGAL = r'\b(s\.?\s?r\.?\s?l\.?(\s?-?\s?d\.?)?|s\.?\s?a\.?|s\.?\s?c\.?\s?s\.?|s\.?\s?n\.?\s?c\.?|ltd|gmbh|srl|sa|ifn|pfa|ii|if)\b'


def norm(s):
    s = ascii(s).strip()
    s = re.sub(r'^\s*s\.?\s?c\.?\s+', '', s)
    s = re.sub(LEGAL, ' ', s)
    return re.sub(r'[^a-z0-9]+', '', s)


def num(v):
    if v is None or v == '': return None
    if isinstance(v, (int, float)): return round(float(v), 2)
    v = str(v).strip().replace(' ', '')
    if re.fullmatch(r'-?[\d.]+,\d+', v): v = v.replace('.', '').replace(',', '.')
    v = v.replace(',', '')
    try: return round(float(v), 2)
    except ValueError: return None


def day(v):
    if isinstance(v, datetime.datetime): return v.date().isoformat()
    if isinstance(v, datetime.date): return v.isoformat()
    m = re.search(r'(\d{1,2})[./-](\d{1,2})[./-](\d{4})', str(v or ''))
    if m:
        try: return datetime.date(int(m[3]), int(m[2]), int(m[1])).isoformat()
        except ValueError: return ''
    return ''


def col(hdr, *keys):
    for i, h in enumerate(hdr):
        if any(k in h for k in keys): return i
    return None


pkg = json.loads(get('https://data.gov.ro/api/3/action/package_show?id=proiecte-contractate'))['result']
latest = {}
for r in pkg['resources']:
    if not (r.get('url') or '').lower().endswith('.xlsx'): continue
    prog = re.split(r'[\s-]+', r['name'].strip())[0].upper()
    if prog not in latest or (r.get('created') or '') > (latest[prog].get('created') or ''): latest[prog] = r
print('programe:', ', '.join(f"{k} ({v['name']})" for k, v in sorted(latest.items())), flush=True)

total = linked = 0
for prog, r in sorted(latest.items()):
    wb = openpyxl.load_workbook(io.BytesIO(get(r['url'])), read_only=True, data_only=True)
    m = re.search(r'(\d{1,2})\s+(\w+)\s+(\d{4})', ascii(r['name']))
    luni = ['ianuarie', 'februarie', 'martie', 'aprilie', 'mai', 'iunie', 'iulie', 'august', 'septembrie', 'octombrie', 'noiembrie', 'decembrie']
    cut = datetime.date(int(m[3]), luni.index(m[2]) + 1, int(m[1])).isoformat() if m and m[2] in luni else ''
    rows = []
    for ws in wb.worksheets:
        hdr, it = None, ws.iter_rows(values_only=True)
        for row in it:
            cells = [ascii(c).replace('\n', ' ').strip() for c in row]
            if hdr is None:
                if any('denumire beneficiar' in c or c in ('beneficiar', 'beneficiar proiect', 'nume beneficiar') for c in cells) and any('smis' in c for c in cells): hdr = cells
                continue
            break
        if hdr is None: continue
        c_smis, c_tit, c_ben = col(hdr, 'smis'), col(hdr, 'titlu proiect', 'titlul proiect', 'denumire proiect'), col(hdr, 'denumire beneficiar', 'nume beneficiar', 'beneficiar')
        c_st, c_en = col(hdr, 'data de incepere'), col(hdr, 'data de finalizare')
        c_jud, c_loc = col(hdr, 'judet'), col(hdr, 'localitate')
        c_el, c_tot, c_stad, c_pl = col(hdr, 'valoarea eligibila'), col(hdr, 'total valoare'), col(hdr, 'stadiu'), col(hdr, 'plati catre')
        for row in it:
            row = list(row)
            g = lambda i: row[i] if i is not None and i < len(row) else None
            smis = re.sub(r'\.0$', '', str(g(c_smis) or '').strip())
            ben = str(g(c_ben) or '').strip()
            if not smis or not ben or not re.search(r'\d', smis): continue
            grant = sum(x for x in (num(g(c_el)), num(g(c_el + 1) if c_el is not None else None)) if x) if c_el is not None else None
            paid = sum(x for x in (num(g(c_pl)), num(g(c_pl + 1) if c_pl is not None else None)) if x) if c_pl is not None else None
            names = [b for b in re.split(r'\s*[;\n]\s*', ben) if b.strip()]
            for b in names:
                b = b.strip()
                m = re.search(r'\b(?:cui|cif|cod fiscal)\s*[:.]?\s*(?:ro)?\s*(\d{2,10})\b', b, re.I) or re.match(r'^[-\s]*(\d{4,10})\s*-', b)
                hint = m[1] if m else ''
                b = re.sub(r'^(l|p\d*|lider|partener\w*|beneficiar\w*)\s*\d*\s*[:.\-]\s*', '', b, flags=re.I)
                b = re.sub(r'^[-\s]*\d{4,10}\s*-\s*', '', b)
                b = re.sub(r',?\s*\b(?:cui|cif|cod fiscal)\s*[:.]?\s*(?:ro)?\s*\d{2,10}\b.*$', '', b, flags=re.I).strip(' ,;-')
                n = norm(b)
                if len(n) < 3: continue
                rows.append({'program': prog, 'smis': smis[:40], 'ben_norm': n, 'cui_hint': hint, 'beneficiary': b[:300],
                             'title': str(g(c_tit) or '').strip()[:500], 'county': str(g(c_jud) or '').strip()[:60],
                             'locality': str(g(c_loc) or '').strip()[:80], 'start': day(g(c_st)), 'end': day(g(c_en)),
                             'eligible': grant, 'total': num(g(c_tot)), 'eu_paid': paid,
                             'status': str(g(c_stad) or '').strip()[:60], 'cut_off': cut})
    seen, uniq = set(), []
    for x in rows:
        k = (x['smis'], x['ben_norm'])
        if k not in seen: seen.add(k); uniq.append(x)
    for i in range(0, len(uniq), 500):
        res = call(uniq[i:i + 500]); total += res.get('upserted', 0); linked += res.get('linked', 0)
    print(f'{prog}: {len(uniq)} proiecte-beneficiari trimise (până acum {total}, legate de firme {linked})', flush=True)
print('gata', total, linked)
