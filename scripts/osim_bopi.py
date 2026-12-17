"""Mărcile înregistrate ale firmelor, din buletinele lunare OSIM (BOPI, secțiunea Mărci), 2006 până azi.

Din fiecare buletin citim:
1. Fișele mărcilor înregistrate: (210) nr. depozit, (111) nr. marcă, (151) data, (732) titular, (540) denumirea mărcii.
   Doar fișele cu număr de marcă (111) sunt mărci înregistrate; cererile admise sau respinse nu au (111) și nu se iau.
2. Tabelul mărcilor reînnoite: nr. marcă (116) și data expirării (186).
3. Tabelele mărcilor radiate, anulate sau decăzute: nr. depozit / nr. marcă.
Paginile au două coloane, deci le citim pe jumătăți. Buletinele vechi au fonturi cu codare greșită („Õi” în loc de „și”):
le reparăm înainte de citire. Datele merg în baza de date prin firms-ingest (osim_upsert); legătura cu firma se face acolo.
Persoanele fizice (titulari fără formă juridică) nu se trimit."""
import concurrent.futures, datetime, io, json, os, re, subprocess, sys, time, unicodedata, urllib.request
import pdfplumber
from pypdf import PdfReader

SB = 'https://xubjpmanwcldkhkdzqfs.supabase.co'
UA = {'User-Agent': 'Mozilla/5.0 (GoTech Insider; +https://insider.gotech.world)'}
BASE = 'https://www.osim.ro'
YEARS = [int(y) for y in os.environ.get('YEARS', '').split(',') if y]
DRY = os.environ.get('DRY') == '1'
LIMIT = int(os.environ.get('LIMIT', '0'))
T0, BUDGET = time.time(), 60 * int(os.environ.get('BUDGET_MIN', '330'))
if not DRY and not os.environ.get('ACTIONS_ID_TOKEN_REQUEST_URL'): sys.exit('rulează doar în GitHub Actions cu permissions: id-token: write')
LUNI = ['ianuarie', 'februarie', 'martie', 'aprilie', 'mai', 'iunie', 'iulie', 'august', 'septembrie', 'octombrie', 'noiembrie', 'decembrie']
FIX = str.maketrans({'|': 'ă', 'Û': 'ț', 'Õ': 'ș', 'Ô': 'Ș', '{': 'Ă', 'Ú': 'Ț'})
WM = lambda o: not (o.get('object_type') == 'char' and (o.get('size') or 0) > 20)


def get(url, tries=4):
    for a in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=300).read()
        except Exception as e:
            if '404' in str(e): return None
            print('retry', url[-70:], e, flush=True); time.sleep(10 * (a + 1))
    return None


def oidc():
    u = os.environ['ACTIONS_ID_TOKEN_REQUEST_URL'] + '&audience=gotech-insider-firms'
    r = urllib.request.Request(u, headers={'Authorization': 'bearer ' + os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']})
    return json.loads(urllib.request.urlopen(r, timeout=30).read())['value']


def call(payload):
    body = json.dumps(payload, ensure_ascii=False).encode()
    for a in range(6):
        try:
            req = urllib.request.Request(SB + '/functions/v1/firms-ingest', data=body, method='POST',
                                         headers={'x-github-oidc': oidc(), 'Content-Type': 'application/json'})
            return json.loads(urllib.request.urlopen(req, timeout=120).read())
        except Exception as e:
            print('retry ingest', payload.get('action'), e, flush=True); time.sleep(10 * (a + 1))
    sys.exit('ingest eșuat')


def ascii(s):
    return unicodedata.normalize('NFKD', str(s or '')).encode('ascii', 'ignore').decode().lower()


FORM = re.compile(r'\b(s\.?\s?r\.?\s?l\.?(\s?-?\s?d\.?)?|s\.?\s?a\.?|s\.?\s?c\.?\s?s\.?|s\.?\s?n\.?\s?c\.?|s\.?\s?c\.?\s?a\.?|srl|sa|ifn|r\.?a\.?|societatea|compania|regia)\b')
LEGAL = r'\b(s\.?\s?r\.?\s?l\.?(\s?-?\s?d\.?)?|s\.?\s?a\.?|s\.?\s?c\.?\s?s\.?|s\.?\s?n\.?\s?c\.?|ltd|gmbh|srl|sa|ifn|pfa|ii|if)\b'


def norm(s):
    s = ascii(s).strip()
    s = re.sub(r'^\s*s\.?\s?c\.?\s+', '', s)
    s = re.sub(LEGAL, ' ', s)
    return re.sub(r'[^a-z0-9]+', '', s)


def ddate(s):
    m = re.search(r'(\d{1,2})[./](\d{1,2})[./](\d{4})', s or '')
    if not m: return ''
    try: return datetime.date(int(m[3]), int(m[2]), int(m[1])).isoformat()
    except ValueError: return ''


def depn(s):
    m = re.search(r'M\s?(\d{4})\s?(\d{4,6})', s or '')
    return 'M %s %s' % (m[1], m[2].zfill(5)) if m else ''


def holders(block):
    """Titularii din câmpul (732): fiecare titular e „NUME, adresă..., ȚARĂ”; păstrăm doar numele firmelor."""
    t = re.sub(r'\s+', ' ', block).strip()
    parts = re.split(r'(?<=ROMANIA)\s+|(?<=ROMÂNIA)\s+', t, flags=re.I)
    out = []
    for p in parts:
        name = p.split(',')[0].strip(' .;')
        if name and FORM.search(ascii(name)) and len(norm(name)) >= 3: out.append(name[:200])
    return out


SAMPLE = ''
GLYPH = re.compile(r'/[gE]\d+')


def tess(png):
    """OCR pentru buletinele 2017-2019, ale căror fonturi nu au tabel de caractere (text „/g23/g7...”)."""
    p = subprocess.run(['tesseract', 'stdin', 'stdout', '-l', 'ron', '--psm', '4'], input=png, capture_output=True, timeout=300)
    t = p.stdout.decode('utf-8', 'ignore')
    t = re.sub(r'\((\d{3})[\)\]}|]', r'(\1)', t)       # „(210]” -> „(210)”
    return re.sub(r'[\(\[{](\d{3})\)', r'(\1)', t)


def ocr_pages(pdf):
    """Fiecare pagină, pe jumătăți (două coloane), citită cu OCR în paralel."""
    jobs = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as ex:
        for page in pdf.pages:
            im = page.to_image(resolution=240).original.convert('L')
            w, h = im.size
            halves = []
            for box in ((0, 0, w // 2, h), (w // 2, 0, w, h)):
                buf = io.BytesIO(); im.crop(box).save(buf, 'PNG')
                halves.append(ex.submit(tess, buf.getvalue()))
            jobs.append(halves)
        return [[f.result() for f in hv] for hv in jobs]


def parse_ocr(pdf):
    regs, renew, gone = {}, {}, set()
    bopi, bdate = '', ''
    for i, (L, R) in enumerate(ocr_pages(pdf)):
        T = L + '\n' + R
        if i < 8 and not bopi:
            n = re.search(r'Nr\.?\s*(\d{1,2})\s*/\s*(20\d\d)', T)
            if n: bopi = '%s/%s' % (n[1].zfill(2), n[2])
        for half in (L, R):
            for rec in records(half): regs[rec['dep']] = rec
        low = ascii(T[:800])
        is_renew = 'expir' in low and ('reinnoit' in low or '(186)' in T or 'data expir' in low)
        is_gone = re.search(r'radiat|anulat|decazut|decaderi|anulari', low) and ('depozit' in low or 'nr. marc' in low)
        for line in T.splitlines():
            line = re.sub(r'\s+', ' ', line).strip()
            if is_renew and re.match(r'R?\d', line):
                m = re.search(r'^R?0*(\d{4,7})(?:\(\d+R\))?.*?(\d{2}[./]\d{2}[./]\d{4})', line)
                if m and ddate(m[2]): renew[m[1]] = ddate(m[2])
            if is_gone:
                d = depn(line)
                if d: gone.add(d)
    return bopi, '', regs, renew, gone


CODE = re.compile(r'\((\d{3})\)')


def records(text):
    """Fișele de marcă dintr-o coloană de text: împărțim la „(210)” și citim câmpurile după coduri."""
    res = []
    for chunk in re.split(r'(?=\(210\))', text):
        if not chunk.startswith('(210)') or '(111)' not in chunk or '(732)' not in chunk: continue
        f, pos = {}, [(m.start(), m.group(1)) for m in CODE.finditer(chunk)]
        for k, (st, code) in enumerate(pos):
            en = pos[k + 1][0] if k + 1 < len(pos) else len(chunk)
            f.setdefault(code, chunk[st + 5:en].strip())
        dep, reg = depn(f.get('210', '')), re.sub(r'\D', '', f.get('111', ''))[:7]
        if not dep or not reg: continue
        mark = re.sub(r'\s+', ' ', f.get('540', '')).strip()
        mark = re.split(r'─|\s\d{1,4}$', mark)[0].strip()[:200]
        hs = holders(f.get('732', ''))
        if hs: res.append({'dep': dep, 'reg': reg.lstrip('0'), 'date': ddate(f.get('151', '')), 'holders': hs, 'mark': mark})
    return res


def bulletin_urls():
    page = get(BASE + '/marci-buletinul-oficial-de-proprietate-industriala') or b''
    if not page:
        sys.exit('::error::Catalogul OSIM nu a răspuns.')
    out = {}
    for u in re.findall(r'href="([^"]+\.pdf)', page.decode('utf-8', 'ignore')):
        u = u.split('?')[0]
        # numele diferă de la an la an: mrc1406.pdf, mrc_12_07_full.pdf, mrc_11-16.pdf, mrc_11_2017.pdf, mrc_4_2024.pdf
        m = (re.search(r'/mrc_?(\d{1,2})[_-](20\d\d|\d\d)(?:_([a-z]+))?\.pdf$', u, re.I)
             or re.search(r'/mrc(\d\d)(\d\d)\.pdf$', u, re.I))
        if not m: continue
        y = int(m[2]) if len(m[2]) == 4 else 2000 + int(m[2])
        if YEARS and y not in YEARS: continue
        u = u if u.startswith('http') else BASE + ('' if u.startswith('/') else '/') + u
        u = re.sub(r'^https?://(www\.)?osim\.ro', BASE, u)
        part = (m.group(3) if m.re.groups > 2 else '') or ''
        key = (y, int(m[1]), '' if part.lower() == 'full' else part.lower())  # 2022 are buletine în două părți (_a, _b)
        if key in out and part.lower() == 'full': out[key] = u
        out.setdefault(key, u)
    if not out and (not YEARS or len(YEARS)>1):
        sys.exit('::error::Catalog OSIM fără buletine pentru perioada de referință.')
    return [out[k] for k in sorted(out)]


def parse_bulletin(b):
    regs, renew, gone = {}, {}, set()
    bopi, bdate = '', ''
    r = PdfReader(io.BytesIO(b))
    with pdfplumber.open(io.BytesIO(b)) as pdf:
        probe = ' '.join((r.pages[k].extract_text() or '') for k in sorted({len(r.pages) // 3, len(r.pages) // 2}))
        if len(GLYPH.findall(probe)) > 50:
            print('  fonturi fără tabel de caractere, citim cu OCR', flush=True)
            bopi, bdate, regs, renew, gone = parse_ocr(pdf)
            if bopi: bdate = '%s-%s-01' % (bopi[-4:], bopi[:2])
            return bopi, bdate, regs, renew, gone
        for i, page in enumerate(pdf.pages):
            raw = r.pages[i].extract_text() or ''
            fix = ('Õi ' in raw or 'Û' in raw or ' m|r' in raw)
            T = raw.translate(FIX) if fix else raw
            if i < 8 and not bopi:
                n = re.search(r'Nr\.?\s*(\d{1,2})/(20\d\d)', T)
                if n: bopi = '%s/%s' % (n[1].zfill(2), n[2])
            if i < 8 and not bdate:
                d = re.search(r'publicat\s*(?:la|în)?\s*(?:data de)?\s*(\d{2}[./]\d{2}[./]20\d\d)', T, re.I)
                if d: bdate = ddate(d[1])
                else:
                    d2 = re.search(r'(\d{1,2})\s+(' + '|'.join(LUNI) + r')\s+(20\d\d)', ascii(T))
                    if d2: bdate = '%s-%02d-%02d' % (d2[3], LUNI.index(d2[2]) + 1, int(d2[1]))
            has_rec, low = '(111)' in T and '(210)' in T, ascii(T[:600])
            is_renew = 'expir' in low and ('reinnoit' in low or '(186)' in T or 'data expir' in low)
            is_gone = re.search(r'radiat|anulat|decazut|decaderi|anulari', low) and ('nr. depozit' in low or 'nr. marc' in low)
            if not (has_rec or is_renew or is_gone): continue
            pg = page.filter(WM)
            if has_rec:
                w = pg.width
                for box in ((0, 0, w / 2, pg.height), (w / 2, 0, w, pg.height)):
                    t = pg.crop(box).extract_text() or ''
                    for rec in records(t.translate(FIX) if fix else t):
                        regs[rec['dep']] = rec
            if is_renew or is_gone:
                for tb in pg.extract_tables() or []:
                    for row in tb:
                        cells = [re.sub(r'\s+', ' ', (c or '').translate(FIX) if fix else (c or '')).strip() for c in row]
                        line = ' '.join(cells)
                        if is_renew:
                            m = re.search(r'\bR?0*(\d{4,7})(?:\(\d+R\))?.*?(\d{2}[./]\d{2}[./]\d{4})', line)
                            if m and re.match(r'R?\d', cells[0] if cells else ''):
                                renew[m[1]] = ddate(m[2])
                        if is_gone:
                            d = depn(line)
                            if d: gone.add(d)
        global SAMPLE
        k = len(pdf.pages) // 3
        SAMPLE = (r.pages[k].extract_text() or '')[:1200] if not regs else ''
    if bopi and (not bdate or bdate[:4] != bopi[-4:]):  # o dată găsită din alt an nu e data buletinului
        mm, yy = bopi.split('/'); bdate = '%s-%s-01' % (yy, mm)
    return bopi, bdate, regs, renew, gone


done = set() if DRY else set(call({'action': 'bopi_done'}) or [])
urls = [u.strip() for u in os.environ.get('URLS', '').split(',') if u.strip()] or bulletin_urls()
if os.environ.get('PART'): urls = urls[int(os.environ['PART'])::int(os.environ.get('PARTS', '1'))]
print('buletine:', len(urls), 'deja citite:', len(done & set(urls)), flush=True)
n = 0
failures = 0
FORCE = os.environ.get('FORCE') == '1'
for u in urls:
    if u in done and not FORCE: continue
    if LIMIT and n >= LIMIT: break
    if time.time() - T0 > BUDGET: print('timpul rulării s-a terminat, continuăm data viitoare', flush=True); break
    b = get(u)
    if not b:
        failures += 1
        print('lipsă', u, flush=True)
        continue
    try:
        bopi, bdate, regs, renew, gone = parse_bulletin(b)
    except Exception as e:
        failures += 1
        print('nu pot citi', u, e, flush=True); continue
    n += 1
    rows = [{'dep': k, 'reg': v['reg'], 'date': v['date'], 'mark': v['mark'], 'holders': v['holders'],
             'tit_norms': [norm(h) for h in v['holders']], 'bopi': bopi, 'bopi_date': bdate} for k, v in regs.items()]
    ren = [{'reg': k, 'until': v} for k, v in renew.items() if v]
    print(f'{u.rsplit("/", 1)[-1]} BOPI {bopi} {bdate}: {len(rows)} mărci ale firmelor, {len(ren)} reînnoiri, {len(gone)} radiate/anulate', flush=True)
    if not rows and SAMPLE: print('  0 fișe; text de probă:', repr(SAMPLE), flush=True)
    if DRY:
        print('  exemple:', rows[:3], ren[:3], sorted(gone)[:3], flush=True); continue
    for i in range(0, len(rows), 400): call({'action': 'osim_upsert', 'rows': rows[i:i + 400]})
    for i in range(0, len(ren), 1000): call({'action': 'osim_renew', 'rows': ren[i:i + 1000]})
    gl = sorted(gone)
    for i in range(0, len(gl), 1000): call({'action': 'osim_gone', 'rows': gl[i:i + 1000]})
    call({'action': 'bopi_done_add', 'url': u, 'rows': len(rows)})
print('gata', n, 'buletine')
if failures:
    sys.exit(f'::error::{failures} buletine OSIM nu au putut fi descărcate sau citite.')
