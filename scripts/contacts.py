"""Datele de contact generale ale firmelor, luate doar de pe site-ul oficial (firms.website).

Reguli:
- Citim pagina principală și cel mult 3 pagini de contact / despre / date firmă de pe același domeniu.
- Păstrăm contactele doar dacă site-ul afișează CUI-ul firmei (pentru site-urile declarate la ONRC verificăm acum;
  cele găsite de noi au fost deja verificate așa). Un domeniu expirat sau redirecționat nu poate da contacte greșite.
- Email: doar adrese generale (office@, contact@, info@, vanzari@ ...) sau numele domeniului (firma@firma.ro).
  Adresele personale (prenume.nume@) nu se păstrează. Decodăm și adresele ascunse de Cloudflare (data-cfemail).
- Telefon: numere românești fixe și mobile, normalizate +40; marcăm fax-ul; excludem numerele care sunt de fapt CUI,
  nr. de înregistrare sau cifre din IBAN. Cel mult 3 telefoane și 3 adrese de email, întâi cele din linkuri tel:/mailto:.
- Fiecare contact păstrează pagina de unde a fost luat.
- Social media: linkurile spre paginile firmei (LinkedIn companie, Facebook, Instagram, YouTube, TikTok, X) puse pe site-ul ei.
  Nu păstrăm profiluri de persoane (linkedin.com/in/...), linkuri de share, postări sau clipuri. Linkurile identice puse pe
  multe site-uri (teme sau agenții web) sunt eliminate la afișare, în baza de date.
Datele merg în baza de date prin firms-ingest (contacts_todo / contacts_apply)."""
import concurrent.futures as cf, html as htmlmod, json, os, re, sys, time, urllib.parse
sys.path.insert(0, os.path.dirname(__file__))
from websearch import fetch, has_cui
import urllib.request

SB = 'https://xubjpmanwcldkhkdzqfs.supabase.co'
LIMIT = int(os.environ.get('LIMIT', '0'))
DRY = os.environ.get('DRY') == '1'
T0, BUDGET = time.time(), 60 * int(os.environ.get('BUDGET_MIN', '300'))
if not DRY and not os.environ.get('ACTIONS_ID_TOKEN_REQUEST_URL'): sys.exit('rulează doar în GitHub Actions cu permissions: id-token: write')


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


ROLE = ('office', 'contact', 'info', 'sales', 'vanzari', 'vanzare', 'comenzi', 'comanda', 'order', 'orders', 'suport', 'support',
        'hello', 'hi', 'secretariat', 'receptie', 'reception', 'marketing', 'hr', 'resurseumane', 'cariere', 'career', 'careers',
        'jobs', 'job', 'recrutare', 'administrativ', 'administratie', 'financiar', 'finance', 'contabilitate', 'accounting',
        'achizitii', 'procurement', 'oferte', 'oferta', 'offer', 'service', 'servicii', 'client', 'clienti', 'customer',
        'customercare', 'relatii', 'relatiiclienti', 'comercial', 'commercial', 'export', 'import', 'booking', 'rezervari',
        'reservations', 'press', 'presa', 'media', 'pr', 'legal', 'juridic', 'gdpr', 'dpo', 'privacy', 'dataprotection',
        'protectiadatelor', 'facturare', 'billing', 'invoice', 'facturi', 'logistica', 'logistics', 'depozit', 'tehnic',
        'technical', 'it', 'helpdesk', 'webmaster', 'magazin', 'shop', 'store', 'expo', 'events', 'evenimente', 'business',
        'partners', 'parteneri', 'general', 'mail', 'email', 'firma', 'company', 'bucuresti', 'cluj', 'iasi', 'timisoara')
PRIMARY = ('office', 'contact', 'info', 'vanzari', 'sales', 'comenzi', 'hello', 'secretariat', 'receptie', 'reception', 'clienti', 'client')
SECONDARY = ('gdpr', 'dpo', 'privacy', 'dataprotection', 'protectiadatelor', 'hr', 'resurseumane', 'cariere', 'career', 'careers', 'jobs', 'job', 'recrutare', 'press', 'presa', 'media', 'webmaster', 'legal', 'juridic')
BAD_DOM = ('example.', 'sentry', 'wixpress', 'domain.', 'yourdomain', 'email.com', 'test.', 'w3.org', 'schema.org', 'godaddy',
           'sentry.io', 'cloudflare', 'googleapis', 'gstatic', 'facebook.com', 'png', 'jpg', 'jpeg', 'gif', 'webp', 'svg')
EMAIL = re.compile(r'(?<![\w.+-])([a-z0-9][a-z0-9._%+-]{0,62})@([a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,24})(?![\w-])', re.I)
LINK = re.compile(r'href=["\']([^"\'#]+)["\'][^>]*>(?:\s*<[^>]+>)*\s*[^<]{0,60}?(contact|despre|about|date firm|date de identificare|sediu|unde ne gasesti|impressum|echipa)', re.I)
PATHS = ('contact', 'contact/', 'contacte', 'contact-us', 'contacteaza-ne', 'despre-noi', 'about', 'about-us', 'ro/contact')


def cf_decode(hexs):
    try:
        b = bytes.fromhex(hexs); k = b[0]
        return ''.join(chr(c ^ k) for c in b[1:])
    except Exception:
        return ''


def text_of(html):
    h = re.sub(r'(?is)<(script|style|noscript)[^>]*>.*?</\1>', ' ', html)
    return htmlmod.unescape(re.sub(r'<[^>]+>', ' ', h))


def emails(html, host):
    out = []
    for hx in re.findall(r'data-cfemail=["\']([0-9a-f]+)["\']', html, re.I): out.append((cf_decode(hx), 2))
    for m in re.findall(r'href=["\']mailto:([^"\'?]+)', html, re.I): out.append((urllib.parse.unquote(m), 2))
    t = text_of(html)
    t = re.sub(r'\s*(\[at\]|\(at\)|\{at\}| at )\s*', '@', t, flags=re.I)
    t = re.sub(r'\s*(\[dot\]|\(dot\)| dot )\s*', '.', t, flags=re.I)
    for a, d in EMAIL.findall(t): out.append(('%s@%s' % (a, d), 1))
    site = host.lower().removeprefix('www.')
    label = site.split('.')[0]
    res = {}
    for e, w in out:
        e = e.strip().strip('.').lower()
        m = EMAIL.fullmatch(e)
        if not m: continue
        loc, dom = m.group(1), m.group(2)
        if any(b in dom for b in BAD_DOM) or loc.startswith(('noreply', 'no-reply', 'donotreply', 'wordpress')): continue
        base = re.sub(r'[\d._-]+', '', loc)
        role = base in ROLE or any(base.startswith(r) and len(base) <= len(r) + 8 and not re.search(r'[._-]', loc[len(r):len(r)+1] or 'x') for r in ROLE if len(r) >= 4)
        same = dom == site or dom.endswith('.' + site)
        if role or (same and base == re.sub(r'[^a-z]', '', label)):
            pr = 3 if base in PRIMARY or (same and base == re.sub(r'[^a-z]', '', label)) else (0 if base in SECONDARY else 1)
            res[e] = res.get(e, 0) + w + pr + (2 if same else 0)
    # dacă firma are adrese pe domeniul ei, nu păstrăm adresele de pe alte domenii (de obicei alte firme din grup)
    if any(e.split('@')[1] == site or e.split('@')[1].endswith('.' + site) for e in res):
        res = {e: w for e, w in res.items() if e.split('@')[1] == site or e.split('@')[1].endswith('.' + site)}
    return res


PHONE = re.compile(r'(?<![\d+])(?:\+\s?4\s?0|0040|40)?[\s.\-/()]*0?\s?([237](?:[\s.\-/()]*\d){8})(?!\d)')


def phones(html, cui, regno):
    out = {}
    for m in re.findall(r'href=["\']tel:([^"\']+)', html, re.I):
        d = re.sub(r'\D', '', urllib.parse.unquote(m))
        out.setdefault(d, [0, 'tel']); out[d][0] += 3
    t = text_of(html)
    for m in PHONE.finditer(t):
        raw = m.group(0)
        d = re.sub(r'\D', '', raw)
        before = t[max(0, m.start() - 30):m.start()].lower()
        if re.search(r'(cui|cif|c\.u\.i|cod fiscal|iban|ro\d\d|j\d\d|reg\.? com|nr\.? (ord|reg)|euid|capital)[\s:.#-]*$', before): continue
        # în text, un număr contează doar dacă are chiar înainte un cuvânt de telefon (altfel pot fi prețuri sau date)
        if not re.search(r'(tel|phone|mobil|fax|gsm|suna|call|contact|centrala|dispecerat|\u260e|\U0001f4de)', before): continue
        kind = 'fax' if 'fax' in before[-14:] else 'tel'
        out.setdefault(d, [0, kind]); out[d][0] += 1
        if kind == 'fax': out[d][1] = 'fax'
    res = {}
    regd = re.sub(r'\D', '', regno or '')
    for d, (w, kind) in out.items():
        d = re.sub(r'^(0040|40)', '', d); d = d[1:] if d.startswith('0') else d
        if len(d) != 9 or d[0] not in '237': continue
        if d in (cui or '') or (regd and d in regd) or len(set(d)) <= 2: continue
        if d[0] == '7' and d[1] not in '2345678': continue
        num = '+40 %s %s %s' % (d[:3], d[3:6], d[6:]) if d[0] == '7' or d[:2] not in ('21', '31') else '+40 %s %s %s' % (d[:2], d[2:5], d[5:])
        res[num] = [res.get(num, [0])[0] + w, 'fax' if kind == 'fax' else ('mobil' if d[0] == '7' else 'fix')]
    return res


SOC = {
    'linkedin': re.compile(r'^https?://(?:[a-z]{2,3}\.|www\.)?linkedin\.com/(company|showcase|school)/([^/?#\s"\']+)', re.I),
    'facebook': re.compile(r'^https?://(?:www\.|m\.|web\.|business\.|[a-z]{2}-[a-z]{2}\.)?(?:facebook|fb)\.com/(?:pg/)?([^/?#\s"\']+)', re.I),
    'instagram': re.compile(r'^https?://(?:www\.)?instagram\.com/([^/?#\s"\']+)', re.I),
    'youtube': re.compile(r'^https?://(?:www\.|m\.)?youtube\.com/((?:channel|c|user)/[^/?#\s"\']+|@[^/?#\s"\']+)', re.I),
    'tiktok': re.compile(r'^https?://(?:www\.)?tiktok\.com/(@[^/?#\s"\']+)/?(?:[?#]|$)', re.I),
    'x': re.compile(r'^https?://(?:www\.|mobile\.)?(?:twitter|x)\.com/([^/?#\s"\']+)', re.I),
}
SOC_BAD = {
    'facebook': {'sharer', 'sharer.php', 'share', 'share.php', 'dialog', 'plugins', 'tr', 'profile.php', 'groups', 'events', 'people', 'watch',
                 'photo', 'photo.php', 'photos', 'story.php', 'hashtag', 'login', 'login.php', 'help', 'policies', 'privacy', 'pages',
                 'permalink.php', 'media', 'ads', 'business', 'marketplace', 'gaming', 'reel', 'reels', 'l.php', 'home.php', 'wordpress',
                 'elementor', 'envato', 'themeforest', 'wix', 'godaddy', 'yourpage', 'yourfacebookpage', 'username', 'page', 'facebook', 'fb'},
    'instagram': {'p', 'reel', 'reels', 'explore', 'accounts', 'stories', 'tv', 'direct', 'instagram', 'username', 'yourusername', 'wordpress', 'elementor'},
    'x': {'intent', 'share', 'home', 'hashtag', 'i', 'search', 'login', 'twitter', 'x', 'username', 'wordpress', 'elementor', 'envato', 'tos', 'privacy'},
    'linkedin': set(), 'youtube': set(), 'tiktok': set(),
}


def socials(html):
    """Linkurile spre profilurile firmei, din href-urile paginii; întoarce {rețea: {url: nr. apariții}}."""
    out = {}
    for u in re.findall(r'href=["\']([^"\']+)["\']', html, re.I):
        u = htmlmod.unescape(u).strip()
        if u.startswith('//'): u = 'https:' + u
        for net, rx in SOC.items():
            m = rx.match(u)
            if not m: continue
            if net == 'linkedin': url = 'https://www.linkedin.com/%s/%s' % (m[1].lower(), m[2].lower())
            elif net == 'facebook':
                h = m[1]
                if h.lower() in SOC_BAD[net] or h.lower().endswith('.php'): break
                url = 'https://www.facebook.com/' + h
            elif net == 'instagram':
                if m[1].lower() in SOC_BAD[net]: break
                url = 'https://www.instagram.com/' + m[1].lower()
            elif net == 'youtube': url = 'https://www.youtube.com/' + m[1]
            elif net == 'tiktok': url = 'https://www.tiktok.com/' + m[1].lower()
            else:
                if m[1].lower() in SOC_BAD[net]: break
                url = 'https://x.com/' + m[1]
            url = urllib.parse.unquote(url).rstrip('/.')
            if len(url) > 200 or '{' in url or '%' in url: break
            out.setdefault(net, {}); out[net][url] = out[net].get(url, 0) + 1
            break
    return out


def crawl(f):
    site, cui = f['website'], f['cui']
    fin, home = fetch(site)
    if not home: return {'cui': cui, 'ok': False, 'why': 'site indisponibil'}
    host = urllib.parse.urlparse(fin).netloc
    pages = [(fin, home)]
    links = [urllib.parse.urljoin(fin, m.group(1)) for m in LINK.finditer(home)]
    tried = {fin}
    for u in [x for x in links if urllib.parse.urlparse(x).netloc == host][:6] + [urllib.parse.urljoin(fin, p) for p in PATHS]:
        if u in tried or len(pages) >= 4: continue
        tried.add(u)
        f2, h2 = fetch(u)
        if h2 and urllib.parse.urlparse(f2 or u).netloc == host: pages.append((f2 or u, h2))
        if len(tried) >= 7: break
    verified = f.get('src') == 'cui' or any(has_cui(h, cui) for _, h in pages)
    if not verified: return {'cui': cui, 'ok': False, 'why': 'site fără CUI'}
    E, P, S = {}, {}, {}
    for u, h in pages:
        for net, d in socials(h).items():
            for url, w in d.items():
                S.setdefault(net, {}); S[net][url] = S[net].get(url, 0) + w + (2 if u == fin else 0)
        for e, w in emails(h, host).items():
            if e in E: E[e][0] += w
            else: E[e] = [w, u]
        for p, (w, kind) in phones(h, cui, f.get('reg_no')).items():
            if p not in P: P[p] = [w, kind, u]
            else: P[p][0] += w
    em = [{'v': e, 'src': s} for e, (w, s) in sorted(E.items(), key=lambda x: -x[1][0])[:3]]
    ph = [{'v': p, 't': k, 'src': s} for p, (w, k, s) in sorted(P.items(), key=lambda x: (x[1][1] == 'fax', -x[1][0]))[:3]]
    so = {net: max(d.items(), key=lambda x: x[1])[0] for net, d in S.items() if d}
    return {'cui': cui, 'ok': True, 'site': fin, 'emails': em, 'phones': ph, 'socials': so}


todo = [] if DRY else call({'action': 'contacts_todo', 'limit': LIMIT or 30000})
if DRY: todo = json.loads(os.environ.get('SAMPLE', '[]'))
if os.environ.get('PART'):  # mai multe joburi în paralel: fiecare ia doar CUI-urile lui
    P, N = int(os.environ['PART']), int(os.environ.get('PARTS', '1'))
    todo = [f for f in todo if int(re.sub(r'\D', '', f['cui']) or 0) % N == P]
print('de verificat:', len(todo), flush=True)
out, stats = [], {'ok': 0, 'cu_contact': 0, 'fara_cui': 0, 'indisponibil': 0}
with cf.ThreadPoolExecutor(64) as ex:
    futs = {ex.submit(crawl, f): f for f in todo}
    for k, fu in enumerate(cf.as_completed(futs)):
        try: r = fu.result()
        except Exception as e: r = {'cui': futs[fu]['cui'], 'ok': False, 'why': 'eroare ' + str(e)[:60]}
        if r['ok']:
            stats['ok'] += 1
            if r['emails'] or r['phones']: stats['cu_contact'] += 1
            if r.get('socials'): stats['cu_social'] = stats.get('cu_social', 0) + 1
        elif r.get('why') == 'site fără CUI': stats['fara_cui'] += 1
        else: stats['indisponibil'] += 1
        out.append(r)
        if DRY: print(json.dumps(r, ensure_ascii=False)[:600], flush=True)
        if not DRY and len(out) >= 200:
            call({'action': 'contacts_apply', 'rows': out}); out = []
        if (k + 1) % 1000 == 0: print(k + 1, stats, flush=True)
        if time.time() - T0 > BUDGET:
            print('timpul rulării s-a terminat', flush=True)
            for x in futs: x.cancel()
            break
if out and not DRY: call({'action': 'contacts_apply', 'rows': out})
print('gata', stats)
