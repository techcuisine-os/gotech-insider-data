"""Căutarea site-ului oficial al unei firme: variante de domeniu din nume, acceptat doar dacă site-ul afișează CUI-ul
(pe homepage sau în paginile de contact, termeni, confidențialitate etc.). Folosit de scripts/web_all.py pentru firmele non-IT."""
import re, ssl, socket, sys, unicodedata, urllib.parse, urllib.request

LEGAL = r'\b(s\.?\s?r\.?\s?l\.?|s\.?\s?a\.?|s\.?\s?c\.?\s?s\.?|s\.?\s?n\.?\s?c\.?|ltd|gmbh|srl|sa|ifn|pfa|ii|if|romania|ro|com|grup|group|the)\b'


def ascii(s):
    return unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()


GENERIC = r'\b(software|solutions?|solutii|consulting|consult|systems?|sisteme|services?|servicii|technologies|technology|tehnologii|tech|it|digital|media|international|internat|impex|trading|com|prod|serv|expert|development|dev|labs?|studio|net|web|data|online|smart|soft|info|computers?|electronics?|electronic|telecom|engineering|inginerie|construct|constructii|construction|transport|transporturi|logistic|logistics|comert|comercial|trade|distributie|distribution|auto|invest|industrial|industries|holding|management|company|companie|serv|service|business|center|centrum|prest|import|export)\b'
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


