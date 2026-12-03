#!/usr/bin/env python3
"""Wrap-up video zilnic (reel 1080x1920): intro + cele mai importante 5 știri ale zilei + final.

1. Alege din Supabase cele 5 articole RO publicate azi, după importanță.
2. Scrie textul pentru voce și aplică regulile de pronunție din data/pronuntie-voce.json.
3. Generează vocea prin ElevenLabs (with-timestamps), câte un segment pe rând, pentru subtitrări exacte.
4. Montează clipul și îl salvează în reels/wrapup-AAAA-LL-ZZ.mp4, plus reels/index.json.
Clipul pleacă pe social media doar după aprobarea redactorului-șef din consolă (tabela reel_approvals).

Rulează din GitHub Actions (.github/workflows/reels.yml). Local: python3 scripts/reel_wrapup.py [--day AAAA-LL-ZZ] [--force]
Variabile: ELEVENLABS_API_KEY (obligatoriu), ELEVENLABS_VOICE_ID, ELEVENLABS_MODEL.
"""
import base64, datetime as dt, json, math, os, pathlib, re, shutil, subprocess, sys, tempfile, urllib.parse, urllib.request
from zoneinfo import ZoneInfo
from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / 'reels'
SB_URL = 'https://xubjpmanwcldkhkdzqfs.supabase.co'
SB_KEY = 'sb_publishable_J7Z2tH44cFh1NqgA_C-R8A_iv9oS166'
TZ = ZoneInfo('Europe/Bucharest')
VOICE_ID = os.environ.get('ELEVENLABS_VOICE_ID', 'S98OhkhaxeAKHEbhoLi7')  # Andrei - Sophisticated and Empathetic (RO)
MODEL = os.environ.get('ELEVENLABS_MODEL', 'eleven_v4')  # același model ca în testele aprobate din ElevenLabs
VOICE_ID_EN = os.environ.get('ELEVENLABS_VOICE_ID_EN', 'JBFqnCBsd6RMkjVDRZzb')  # George (EN), vocea pentru varianta LinkedIn
DAYS_EN = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
MONTHS_EN = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
NUM_EN = ['Zero', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine']
ZILE = ['luni', 'marți', 'miercuri', 'joi', 'vineri', 'sâmbătă', 'duminică']
LUNI = ['ianuarie', 'februarie', 'martie', 'aprilie', 'mai', 'iunie', 'iulie', 'august', 'septembrie', 'octombrie', 'noiembrie', 'decembrie']
LITERE = {'A': 'A', 'B': 'Be', 'C': 'Ce', 'D': 'De', 'E': 'E', 'F': 'Fe', 'G': 'Ghe', 'H': 'Ha', 'I': 'I', 'J': 'Je', 'K': 'Ka', 'L': 'Le', 'M': 'Me',
          'N': 'Ne', 'O': 'O', 'P': 'Pe', 'Q': 'Ku', 'R': 'Re', 'S': 'Se', 'T': 'Te', 'U': 'U', 'V': 'Ve', 'W': 'Dublu ve', 'X': 'Ics', 'Y': 'I grec', 'Z': 'Ze'}
MAX_CHARS = 1230  # ~85-88 de secunde de voce; Facebook Reels acceptă maximum 90 de secunde

W, H, FPS = 1080, 1920, 30
ORANGE, BG, INK, MUTE, PANEL = (240, 85, 33), (8, 8, 10), (255, 255, 255), (154, 154, 160), (24, 24, 28)


# ---------- date ----------
def sb(path):
    req = urllib.request.Request(f'{SB_URL}/rest/v1/{path}', headers={'apikey': SB_KEY, 'Authorization': f'Bearer {SB_KEY}'})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def pick(day):
    start = dt.datetime.combine(day, dt.time(0, 0), TZ).astimezone(dt.timezone.utc)
    end = start + dt.timedelta(days=1)
    q = (f"articles?select=slug,title,dek,topic,importance,published_at,image_url&status=eq.Publicat&lang=eq.RO"
         f"&published_at=gte.{urllib.parse.quote(start.isoformat())}&published_at=lt.{urllib.parse.quote(end.isoformat())}"
         f"&order=importance.desc.nullslast,published_at.desc&limit=5")
    rows = sb(q)
    if len(rows) < 5:  # completează cu ultimele 24 de ore, ca să avem mereu 5
        prev = start - dt.timedelta(hours=12)
        more = sb(q.replace(urllib.parse.quote(start.isoformat()), urllib.parse.quote(prev.isoformat())))
        rows += [r for r in more if r['slug'] not in {x['slug'] for x in rows}][:5 - len(rows)]
    return rows


def to_en(arts):
    """Aceleași 5 știri, în traducerea lor în engleză (pentru varianta LinkedIn). Dacă lipsește traducerea, rămâne RO."""
    ids = sb('articles?select=id,slug&slug=in.(' + ','.join(a['slug'] for a in arts) + ')')
    by_slug = {r['slug']: r['id'] for r in ids}
    out = []
    for a in arts:
        en = sb(f"articles?select=slug,title,dek,topic,image_url&lang=eq.EN&translation_of=eq.{by_slug.get(a['slug'])}&limit=1") if by_slug.get(a['slug']) else []
        out.append(dict(en[0], ro_slug=a['slug']) if en else dict(a, ro_slug=a['slug']))
    return out


# ---------- text ----------
def sentences(t):
    return [s.strip() for s in re.split(r'(?<=[.!?])\s+', (t or '').strip()) if s.strip()]


def news_text(a, budget):
    t = a['title'].rstrip('.') + '.'
    for s in sentences(a.get('dek')):
        if len(t) + len(s) + 1 > budget:
            break
        t += ' ' + s
    return t


def build_script(day, arts, lang='ro'):
    if lang == 'en':
        data = f'{day.day} {MONTHS_EN[day.month - 1]}'
        intro = f"Hi! It's {DAYS_EN[day.weekday()]}, {data}, and this is GoTech Insider with the daily wrap-up: the most important tech and business stories from Romania."
        outro = "That's the news for today. Full stories and sources are on GoTech Insider, at insider.gotech.world. " + ('See you on Monday!' if day.weekday() == 4 else 'See you tomorrow evening!')
    else:
        zi, data = ZILE[day.weekday()], f'{day.day} {LUNI[day.month - 1]}'
        intro = f'Salutare! Azi e {zi}, {data}, și ești pe GoTech Insider, cu wrap-up-ul zilei: cele mai importante știri din tehnologie și business.'
        outro = 'Acestea au fost știrile zilei. Toate detaliile, cu surse, le găsești pe GoTech Insider, la insider.gotech.world. ' + ('Ne auzim luni, săptămâna viitoare!' if day.weekday() == 4 else 'Ne auzim mâine seară!')
    budget = max(110, (MAX_CHARS - len(intro) - len(outro)) // max(1, len(arts)))
    segs = [{'kind': 'intro', 'text': intro}]
    for a in arts:
        segs.append({'kind': 'news', 'lang': lang, 'slug': a.get('ro_slug', a['slug']), 'image': a.get('image_url') or '', 'topic': a.get('topic') or '', 'title': a['title'], 'text': news_text(a, budget)})
    segs.append({'kind': 'outro', 'text': outro})
    return segs, data


def _site_file(rel, timeout=60):
    """Fișierele site-ului (regulile de pronunție, imaginile articolelor) se citesc de pe insider.gotech.world,
    pentru că scriptul rulează din repository-ul public gotech-insider-data; copia locală rămâne doar ca rezervă."""
    url = 'https://insider.gotech.world/' + urllib.parse.quote(rel.lstrip('/'))
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'GoTechInsiderBot/1.0'}), timeout=timeout) as r:
            return r.read()
    except Exception as e:
        print(f'::warning::nu am putut citi {url}: {e}')
        return None


_rules_raw = _site_file('data/pronuntie-voce.json')
RULES = json.loads(_rules_raw) if _rules_raw else json.loads((ROOT / 'data' / 'pronuntie-voce.json').read_text())

def article_image(s, tmp):
    """Imaginea articolului: din copia locală dacă există, altfel descărcată de pe site."""
    img = s.get('image') or ''
    if s.get('lang') == 'en' and '-en.' not in img:
        # varianta în engleză folosește cardul tradus (img/<slug-ro>-en.webp), dacă există pe site
        raw = _site_file(f"img/{s['slug']}-en.webp")
        if raw and raw[:4] == b'RIFF':
            p = pathlib.Path(tmp) / f"img-{s['slug']}-en.webp"; p.write_bytes(raw); return p
        print(f"::warning::Cardul din wrap-up-ul în engleză pentru {s['slug']} e în română (lipsește img/{s['slug']}-en.webp).")
    if img and not img.startswith('http') and (ROOT / img).exists():
        return ROOT / img
    loc = next((x for x in (ROOT / 'img').glob(s['slug'] + '.*')), None)
    if loc:
        return loc
    raw = None
    if img.startswith('http'):
        try:
            with urllib.request.urlopen(urllib.request.Request(img, headers={'User-Agent': 'GoTechInsiderBot/1.0'}), timeout=60) as r:
                raw = r.read()
        except Exception as e:
            print(f'::warning::imaginea {img}: {e}')
    elif img:
        raw = _site_file(img)
    if not raw:
        return None
    p = pathlib.Path(tmp) / ('img-' + s['slug'] + (pathlib.Path(urllib.parse.urlparse(img).path).suffix or '.jpg'))
    p.write_bytes(raw)
    return p

CUVINTE = {'ANAF', 'SEAP', 'ANCOM', 'NATO', 'SAP', 'OPEC', 'FIFA', 'UNESCO', 'AROBS', 'NASA', 'ANPC', 'UNICEF', 'CERN', 'CEC'}  # acronime citite ca un cuvânt


def num_en(n):
    ones = ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve', 'thirteen',
            'fourteen', 'fifteen', 'sixteen', 'seventeen', 'eighteen', 'nineteen']
    tens = ['', '', 'twenty', 'thirty', 'forty', 'fifty', 'sixty', 'seventy', 'eighty', 'ninety']
    if n < 20: return ones[n]
    if n < 100: return tens[n // 10] + ('' if n % 10 == 0 else ' ' + ones[n % 10])
    return ' '.join(ones[int(c)] for c in str(n))


def brand_digits(core):
    """Cifrele lipite de un nume de brand se citesc în engleză: 1Password = One Password, Outcome1 = Outcome One,
    Web3 = Web Three, iPhone16 = iPhone Sixteen. Numerele obișnuite (758, 2,3, 15%) și codurile scurte (T3, 4G) rămân."""
    letters = re.sub(r'[^A-Za-z]', '', core)
    if len(letters) >= 3 and re.search(r'\d', core) and re.fullmatch(r'[A-Za-z0-9]+', core):
        return re.sub(r'\s+', ' ', re.sub(r'\d+', lambda m: f' {num_en(int(m.group())).title()} ', core)).strip()
    return None


def spoken(word, lang='ro'):
    """Forma rostită a unui cuvânt din subtitrare (regulile de pronunție)."""
    m = re.match(r'^([„"«(]*)(.*?)([.,:;!?”"»)]*)$', word)
    lead, core, tail = m.groups()
    if lang == 'en':
        rep = RULES.get('inlocuiri_en', {}).get(core) or brand_digits(core)
        return lead + (rep if rep is not None else core) + tail
    rep = RULES['inlocuiri'].get(core)
    if rep is None:
        rep = brand_digits(core)
    if rep is None:
        m2 = re.fullmatch(r'([A-Za-zĂÂÎȘȚ]{2,5})(-[a-zăâîșț]+)?', core)
        if m2 and m2.group(2) and m2.group(1) in RULES['inlocuiri']:  # CEO-ul, ADR-ul: forma rostită + terminația
            rep = RULES['inlocuiri'][m2.group(1)] + m2.group(2)
        elif m2 and m2.group(1).isupper() and m2.group(1) not in CUVINTE:
            # regula din backend: acronimele românești necunoscute se citesc pe litere, în română
            rep = ' '.join(LITERE.get(c, c) for c in m2.group(1)) + (m2.group(2) or '')
    return lead + (rep if rep is not None else core) + tail


# ---------- voce ----------
# tempo-ul vocii: româna puțin mai alertă (cerut pe 27 noiembrie 2026); ElevenLabs acceptă 0.7–1.2
SPEED = {'ro': float(os.environ.get('VOICE_SPEED_RO') or 1.1), 'en': float(os.environ.get('VOICE_SPEED_EN') or 1.0)}


def tts(text, voice_id=None, lang='ro'):
    body = json.dumps({'text': text, 'model_id': MODEL, 'voice_settings': {'stability': 0.5, 'similarity_boost': 0.75,
                                                                            'speed': SPEED.get(lang, 1.0)}}).encode()
    req = urllib.request.Request(f'https://api.elevenlabs.io/v1/text-to-speech/{voice_id or VOICE_ID}/with-timestamps?output_format=mp3_44100_128',
                                 data=body, headers={'xi-api-key': os.environ['ELEVENLABS_API_KEY'], 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.load(r)


def voice(segs, tmp, lang='ro'):
    """Un fișier audio per segment; întoarce cuvintele subtitrării cu timpii lor."""
    words, parts, t = [], [], 0.3
    for k, s in enumerate(segs):
        caps = s['text'].split()
        sp_words = [spoken(w, lang) for w in caps]
        sp_text = ' '.join(sp_words)
        r = tts(sp_text, VOICE_ID_EN if lang == 'en' else VOICE_ID, lang)
        mp3 = tmp / f's{k}.mp3'; mp3.write_bytes(base64.b64decode(r['audio_base64']))
        al = r.get('alignment') or r.get('normalized_alignment')
        st, en = al['character_start_times_seconds'], al['character_end_times_seconds']
        dur = float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(mp3)]))
        pos = 0
        for cw, sw in zip(caps, sp_words):
            a, b = pos, min(pos + len(sw) - 1, len(st) - 1)
            words.append({'w': cw, 's': t + st[min(a, len(st) - 1)], 'e': t + en[b], 'seg': k})
            pos += len(sw) + 1
        s['t0'], s['t1'] = t, t + dur
        parts.append((mp3, t)); t += dur + 0.45
    total = t + 0.8
    filt = ''.join(f'[{i}:a]aresample=44100,adelay={int(p[1] * 1000)}|{int(p[1] * 1000)}[a{i}];' for i, p in enumerate(parts))
    filt += ''.join(f'[a{i}]' for i in range(len(parts))) + f'amix=inputs={len(parts)}:normalize=0,apad,atrim=0:{total:.2f}[o]'
    cmd = ['ffmpeg', '-y', '-loglevel', 'error']
    for p, _ in parts: cmd += ['-i', str(p)]
    subprocess.run(cmd + ['-filter_complex', filt, '-map', '[o]', str(tmp / 'voice.wav')], check=True)
    return words, total


# ---------- montaj ----------
def fonts(tmp):
    from fontTools.ttLib import TTFont
    from fontTools.merge import Merger
    src = ROOT / 'scripts' / 'fonts'; out = {}
    for fam, w in [('onest', '500'), ('onest', '700'), ('literata', '700')]:
        files = []
        for sub in ('latin', 'latin-ext'):
            f = TTFont(src / f'{fam}-{sub}-{w}-normal.woff2'); f.flavor = None
            p = tmp / f'{fam}-{sub}-{w}.ttf'; f.save(p); files.append(str(p))
        m = Merger().merge(files); p = tmp / f'{fam}-{w}.ttf'; m.save(p); out[f'{fam}-{w}'] = str(p)
    return out


def render(segs, words, total, data, tmp, dest, lang='ro'):
    Lb = LABELS[lang]
    fp = fonts(tmp)
    F = lambda n, s: ImageFont.truetype(fp[n], s)
    CAP, KICK, HEAD, BIG = F('onest-700', 52), F('onest-700', 36), F('literata-700', 52), F('literata-700', 88)
    # Zona sigură comună TikTok / Reels / Shorts / Stories (1080x1920): sus ~280px bara de căutare/header,
    # jos ~480px descrierea + numele contului, dreapta ~140px butoanele. Margini egale stânga/dreapta,
    # tot conținutul și textul centrate pe axa verticală a cadrului.
    SL, SR, ST, SB = 140, W - 140, 300, 1440
    SW, CX = SR - SL, (SL + SR) // 2
    for h in (60, 110):
        subprocess.run(['rsvg-convert', '-h', str(h), str(ROOT / 'gotech-insider-logo-white.svg'), '-o', str(tmp / f'logo{h}.png')], check=True)
    LOGO, LOGO_B = Image.open(tmp / 'logo60.png').convert('RGBA'), Image.open(tmp / 'logo110.png').convert('RGBA')
    imgs = {}
    for s in segs:
        if s['kind'] == 'news':
            p = article_image(s, tmp)
            imgs[s['slug']] = Image.open(p).convert('RGB') if p and pathlib.Path(p).exists() else None
    groups, g = [], []
    for i, wd in enumerate(words):
        g.append(wd); nxt = words[i + 1] if i + 1 < len(words) else None
        if wd['w'][-1] in '.?!:,' or len(' '.join(x['w'] for x in g)) > 20 or not nxt or nxt['seg'] != wd['seg']:
            groups.append(g); g = []

    def wrap(d, text, font, maxw):
        lines, line = [], ''
        for w_ in text.split():
            t = (line + ' ' + w_).strip()
            if d.textlength(t, font=font) <= maxw: line = t
            else: lines.append(line); line = w_
        return lines + [line]
    ease = lambda x: 1 - (1 - max(0, min(1, x))) ** 3
    fade = lambda c, a: tuple(int(BG[i] + (c[i] - BG[i]) * a) for i in range(3))
    news = [s for s in segs if s['kind'] == 'news']

    def frame(tm):
        im = Image.new('RGB', (W, H), BG); d = ImageDraw.Draw(im)
        k = max(i for i, s in enumerate(segs) if i == 0 or tm >= s['t0'] - 0.2)
        s = segs[k]; a = ease((tm - s['t0']) / 0.45)
        if s['kind'] == 'intro':
            im.paste(LOGO_B, (CX - LOGO_B.width // 2, 560 - int((1 - a) * 40)), LOGO_B)
            for txt, font, col, y in [(Lb['title'], BIG, INK, 740), (data + ' ' + str(DAY.year), KICK, ORANGE, 870),
                                      (Lb['sub'].format(n=len(news)), KICK, MUTE, 935)]:
                d.text((CX - d.textlength(txt, font=font) / 2, y), txt, font=font, fill=fade(col, a))
        elif s['kind'] == 'news':
            n = news.index(s) + 1
            im.paste(LOGO, (CX - LOGO.width // 2, ST), LOGO)
            lab = f'{n}/{len(news)}'; d.text((CX - d.textlength(lab, font=KICK) / 2, ST + 72), lab, font=KICK, fill=ORANGE)
            ph = imgs.get(s['slug'])
            if ph:
                z = 1.0 + 0.05 * ((tm - s['t0']) / max(1, s['t1'] - s['t0']))
                BW, BH = SW, 430
                pw = int(BW * z); phh = int(pw * ph.height / ph.width)
                if phh < BH: phh = BH; pw = int(BH * ph.width / ph.height)
                p = ph.resize((pw, phh), Image.LANCZOS).crop(((pw - BW) // 2, (phh - BH) // 2, (pw - BW) // 2 + BW, (phh - BH) // 2 + BH))
                m = Image.new('L', (BW, BH), 0); ImageDraw.Draw(m).rounded_rectangle((0, 0, BW, BH), radius=22, fill=255)
                im.paste(p, (SL, 430 + int((1 - a) * 40)), m)
            tp = (TOPIC_EN.get(s['topic'], s['topic']) if lang == 'en' else s['topic']).upper(); d.text((CX - d.textlength(tp, font=KICK) / 2, 895), tp, font=KICK, fill=fade(ORANGE, a))
            bw = int(110 * a); d.rectangle((CX - bw // 2, 945, CX + bw // 2, 952), fill=ORANGE)
            y = 975 + int((1 - a) * 30)
            for ln in wrap(d, s['title'], HEAD, SW)[:3]:
                d.text((CX - d.textlength(ln, font=HEAD) / 2, y), ln, font=HEAD, fill=fade(INK, a)); y += 64
        else:
            im.paste(LOGO_B, (CX - LOGO_B.width // 2, 560), LOGO_B)
            t1 = Lb['more']; d.text((CX - d.textlength(t1, font=HEAD) / 2, 750), t1, font=HEAD, fill=fade(INK, a))
            url = 'insider.gotech.world'
            d.rounded_rectangle((SL + 60, 860, SR - 60, 960), radius=50, outline=ORANGE, width=4)
            d.text((CX - d.textlength(url, font=KICK) / 2, 888), url, font=KICK, fill=fade(INK, a))
            t3 = Lb['daily']; d.text((CX - d.textlength(t3, font=KICK) / 2, 1010), t3, font=KICK, fill=fade(MUTE, a))
        cur = next((gr for gr in groups if gr[0]['s'] - 0.05 <= tm <= gr[-1]['e'] + 0.15), None)
        if cur:
            lines = wrap(d, ' '.join(x['w'] for x in cur), CAP, SW - 60)
            by = SB - len(lines) * 68 - 36; d.rounded_rectangle((SL, by, SR, SB), radius=24, fill=PANEL)
            y, idx = by + 20, 0
            for ln in lines:
                x = CX - d.textlength(ln, font=CAP) / 2
                for tok in ln.split():
                    wd = cur[idx]; idx += 1
                    d.text((x, y), tok, font=CAP, fill=ORANGE if wd['s'] <= tm <= wd['e'] + 0.05 else INK)
                    x += d.textlength(tok + ' ', font=CAP)
                y += 68
        d.rectangle((0, H - 10, int(W * tm / total), H), fill=ORANGE)
        return im

    fr = tmp / 'frames'; fr.mkdir()
    for f in range(int(total * FPS)):
        frame(f / FPS).save(fr / f'{f:05d}.png', compress_level=1)
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-framerate', str(FPS), '-i', str(fr / '%05d.png'), '-i', str(tmp / 'voice.wav'),
                    '-c:v', 'libx264', '-preset', os.environ.get('X264_PRESET', 'veryfast'), '-crf', os.environ.get('X264_CRF', '21'), '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '160k',
                    '-t', f'{total:.2f}', '-movflags', '+faststart', str(dest)], check=True)
    frame(segs[1]['t0'] + 3 if len(segs) > 2 else 2).save(dest.with_suffix('.jpg'), quality=85)

LABELS = {
    'ro': {'title': 'Wrap-up-ul zilei', 'sub': 'Tehnologie și business, în {n} știri', 'more': 'Toate detaliile, cu surse', 'daily': 'Wrap-up în fiecare seară, de luni până vineri'},
    'en': {'title': 'Daily wrap-up', 'sub': 'Tech and business, in {n} stories', 'more': 'Full stories, with sources', 'daily': 'A new wrap-up every weekday evening'},
}
TOPIC_EN = {'Global': 'Global', 'Stat digital': 'Digital state', 'Companii și digitalizare': 'Business & digital', 'Securitate': 'Security', 'Startup': 'Startups',
            'AI': 'AI', 'Bani și investiții': 'Money & investment', 'Smart city': 'Smart city'}


def render_anim(segs, words, total, data, tmp, dest, lang='ro', prof=None, stills=None):
    """Varianta animată: fundal cu lumină în mișcare, tranziții, text care apare cuvânt cu cuvânt,
    imagine cu zoom și panoramare, bară de progres pe știri, cuvântul rostit evidențiat. Tot centrat, în zona sigură."""
    import math
    Lb = LABELS[lang]
    fp = fonts(tmp)
    F = lambda n, s: ImageFont.truetype(fp[n], s)
    CAP, KICK, HEAD, BIG, SMALL = F('onest-700', 52), F('onest-700', 34), F('literata-700', 54), F('literata-700', 92), F('onest-500', 34)
    HEADS = [(F('literata-700', z), int(z * 1.22)) for z in (54, 48, 44, 40)]
    SL, SR, ST, SB = 140, W - 140, 300, 1440
    SW, CX = SR - SL, W // 2
    for h in (60, 120):
        subprocess.run(['rsvg-convert', '-h', str(h), str(ROOT / 'gotech-insider-logo-white.svg'), '-o', str(tmp / f'logo{h}.png')], check=True)
    LOGO, LOGO_B = Image.open(tmp / 'logo60.png').convert('RGBA'), Image.open(tmp / 'logo120.png').convert('RGBA')
    imgs = {}
    for s in segs:
        if s['kind'] == 'news':
            p = article_image(s, tmp)
            imgs[s['slug']] = Image.open(p).convert('RGB') if p and pathlib.Path(p).exists() else None
    news = [s for s in segs if s['kind'] == 'news']
    groups, g = [], []
    for i, wd in enumerate(words):
        g.append(wd); nxt = words[i + 1] if i + 1 < len(words) else None
        if wd['w'][-1] in '.?!:,' or len(' '.join(x['w'] for x in g)) > 20 or not nxt or nxt['seg'] != wd['seg']:
            groups.append(g); g = []

    # fundal: lumină portocalie difuză care se mișcă lent + grilă fină de puncte
    glow = Image.new('L', (900, 900), 0); gd = ImageDraw.Draw(glow)
    for r in range(450, 0, -6):
        gd.ellipse((450 - r, 450 - r, 450 + r, 450 + r), fill=int(70 * (1 - r / 450) ** 2))
    glow_rgba = Image.new('RGBA', glow.size, ORANGE + (0,)); glow_rgba.putalpha(glow)
    dots = Image.new('RGBA', (W, H + 60), (0, 0, 0, 0)); dd = ImageDraw.Draw(dots)
    for y in range(0, H + 60, 60):
        for x in range(30, W, 60):
            dd.ellipse((x - 2, y - 2, x + 2, y + 2), fill=(255, 255, 255, 14))
    card_mask = {}

    ease = lambda x: 1 - (1 - max(0.0, min(1.0, x))) ** 3
    back = lambda x: (lambda c: 1 + 2.7 * (c - 1) ** 3 + 1.7 * (c - 1) ** 2)(max(0.0, min(1.0, x)))  # ușor peste țintă, apoi revine

    def wrap(d, text, font, maxw):
        lines, line = [], ''
        for w_ in text.split():
            t = (line + ' ' + w_).strip()
            if d.textlength(t, font=font) <= maxw: line = t
            else: lines.append(line); line = w_
        return lines + [line]

    def text(layer, xy, t, font, col, a):
        if a <= 0: return
        ImageDraw.Draw(layer).text(xy, t, font=font, fill=col + (int(255 * min(1, a)),))

    def stagger(layer, d, t, font, y, t_rel, col=INK, hi=None, step=0.07, lh=66, maxw=SW, maxl=3):
        """Text centrat care apare cuvânt cu cuvânt, fiecare urcând puțin."""
        k = 0
        for ln in wrap(d, t, font, maxw)[:maxl]:
            x = CX - d.textlength(ln, font=font) / 2
            for tok in ln.split():
                a = ease((t_rel - k * step) / 0.35)
                c = ORANGE if hi and hi(tok) else col
                text(layer, (x, y + (1 - a) * 26), tok, font, c, a)
                x += d.textlength(tok + ' ', font=font); k += 1
            y += lh
        return y

    def short_title(t):
        """Pe ecran: titlul întreg dacă e scurt; altfel prima lui frază (restul se aude în voce)."""
        return t.split('. ')[0].rstrip('.') if len(t) > 95 and '. ' in t else t

    def fit_title(d, t):
        """Cel mai mare font la care titlul încape în maximum 4 rânduri, fără să fie tăiat."""
        t = short_title(t)
        for i_, (f_, lh_) in enumerate(HEADS):
            if len(wrap(d, t, f_, SW)) <= (3 if i_ == 0 else 4): return f_, lh_  # fontul mare doar pe max. 3 rânduri
        return HEADS[-1]

    has_num = lambda tok: any(ch.isdigit() for ch in tok) or tok.strip('.,:;') in ('milion', 'milioane', 'million', 'miliarde', 'billion', 'lei', 'euro', '€')

    def frame(tm):
        im = Image.new('RGBA', (W, H), BG + (255,))
        gx = int(CX - 450 + 260 * math.sin(tm * 0.35)); gy = int(700 + 380 * math.sin(tm * 0.23 + 1))
        im.alpha_composite(glow_rgba, (gx, gy))
        im.alpha_composite(dots.crop((0, int(tm * 12) % 60, W, int(tm * 12) % 60 + H)))
        lay = Image.new('RGBA', (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
        k = max(i for i, s in enumerate(segs) if i == 0 or tm >= s['t0'] - 0.2)
        s = segs[k]; r = tm - s['t0']
        if s['kind'] == 'intro':
            sc = 0.85 + 0.15 * back(r / 0.6); lg = LOGO_B.resize((int(LOGO_B.width * sc), int(LOGO_B.height * sc)), Image.LANCZOS)
            lg.putalpha(lg.getchannel('A').point(lambda v: int(v * ease(r / 0.4))))
            lay.alpha_composite(lg, (CX - lg.width // 2, 560 - lg.height // 2 + 40))
            stagger(lay, d, Lb['title'], BIG, 700, r - 0.35, step=0.12, lh=100)
            y = d.textbbox((0, 700), Lb['title'], font=BIG)[3] - 10  # marginea de jos reală a literelor
            bw = int(260 * ease((r - 0.9) / 0.5)); d.rectangle((CX - bw // 2, y + 26, CX + bw // 2, y + 33), fill=ORANGE + (255,))
            dt_ = data + ' ' + str(DAY.year); text(lay, (CX - d.textlength(dt_, font=KICK) / 2, y + 60), dt_, KICK, ORANGE, ease((r - 1.1) / 0.4))
            sub = Lb['sub'].format(n=len(news)); text(lay, (CX - d.textlength(sub, font=SMALL) / 2, y + 112), sub, SMALL, MUTE, ease((r - 1.3) / 0.4))
            for i in range(len(news)):  # cele 5 știri care urmează, ca puncte care apar pe rând
                a = back((r - 1.6 - i * 0.12) / 0.35); rr = int(9 * a)
                cx = CX + (i - (len(news) - 1) / 2) * 44
                if rr > 0: d.ellipse((cx - rr, y + 200 - rr, cx + rr, y + 200 + rr), fill=ORANGE + (255,))
        elif s['kind'] == 'news':
            n = news.index(s)
            lay.alpha_composite(LOGO, (CX - LOGO.width // 2, ST))
            # bara de progres: câte un segment pe știre, cel curent se umple pe durata știrii
            sw_, gap = 96, 12; x0 = CX - (len(news) * sw_ + (len(news) - 1) * gap) // 2
            for i in range(len(news)):
                xa = x0 + i * (sw_ + gap); d.rounded_rectangle((xa, ST + 84, xa + sw_, ST + 92), radius=4, fill=(255, 255, 255, 50))
                f = 1 if i < n else (max(0, min(1, r / max(1, s['t1'] - s['t0']))) if i == n else 0)
                if f > 0: d.rounded_rectangle((xa, ST + 84, xa + max(8, int(sw_ * f)), ST + 92), radius=4, fill=ORANGE + (255,))
            ph = imgs.get(s['slug'])
            BW, BH, by = SW, 430, 440
            a = ease(r / 0.5)
            if ph:
                prog = max(0, min(1, r / max(1, s['t1'] - s['t0'])))
                z = 1.0 + 0.06 * prog  # zoom lent, centrat: imaginile au text, nu tăiem din ele
                pw = int(BW * z); phh = int(pw * ph.height / ph.width)
                if phh < int(BH * z): phh = int(BH * z); pw = int(phh * ph.width / ph.height)
                big = ph.resize((pw, phh), Image.BILINEAR)
                ox = (pw - BW) // 2; oy = (phh - BH) // 2
                crop = big.crop((ox, oy, ox + BW, oy + BH)).convert('RGBA')
                if BW not in card_mask:
                    m = Image.new('L', (BW, BH), 0); ImageDraw.Draw(m).rounded_rectangle((0, 0, BW, BH), radius=26, fill=255); card_mask[BW] = m
                crop.putalpha(card_mask[BW].point(lambda v: int(v * a)))
                lay.alpha_composite(crop, (SL, by + int((1 - a) * 70)))
            tp = (TOPIC_EN.get(s['topic'], s['topic']) if lang == 'en' else s['topic']).upper()
            pa = back((r - 0.25) / 0.4); tw = d.textlength(tp, font=KICK)
            if pa > 0:
                d.rounded_rectangle((CX - tw / 2 - 22, 900, CX + tw / 2 + 22, 952), radius=26, outline=ORANGE + (int(255 * min(1, pa)),), width=3)
                text(lay, (CX - tw / 2, 907), tp, KICK, ORANGE, min(1, pa))
            hf, hl = fit_title(d, s['title'])
            stagger(lay, d, short_title(s['title']), hf, 985, r - 0.45, hi=has_num, step=0.05, lh=hl, maxl=4)
        else:
            sc = 0.9 + 0.1 * back(r / 0.5); lg = LOGO_B.resize((int(LOGO_B.width * sc), int(LOGO_B.height * sc)), Image.LANCZOS)
            lay.alpha_composite(lg, (CX - lg.width // 2, 560 - lg.height // 2 + 40))
            y = stagger(lay, d, Lb['more'], HEAD, 720, r - 0.3, step=0.09)
            # chenarul adresei se desenează de jur împrejur, apoi adresa apare literă cu literă
            pr = ease((r - 0.8) / 0.7); x1, y1, x2, y2 = SL + 60, y + 30, SR - 60, y + 130
            if pr > 0:
                per = 2 * ((x2 - x1) + (y2 - y1)); L_ = per * pr
                segs_ = [((x1, y1), (x2, y1)), ((x2, y1), (x2, y2)), ((x2, y2), (x1, y2)), ((x1, y2), (x1, y1))]
                for (ax, ay), (bx, by_) in segs_:
                    ln_ = abs(bx - ax) + abs(by_ - ay)
                    if L_ <= 0: break
                    f = min(1, L_ / ln_); d.line((ax, ay, ax + (bx - ax) * f, ay + (by_ - ay) * f), fill=ORANGE + (255,), width=5); L_ -= ln_
            url = 'insider.gotech.world'; nch = int(len(url) * max(0, min(1, (r - 1.3) / 0.9)))
            text(lay, (CX - d.textlength(url, font=KICK) / 2, y + 62), url[:nch], KICK, INK, 1)
            text(lay, (CX - d.textlength(Lb['daily'], font=SMALL) / 2, y + 175), Lb['daily'], SMALL, MUTE, ease((r - 2.3) / 0.5))
        # subtitrarea: caseta apare de jos, cuvântul rostit are fundal portocaliu
        cur = next((gr for gr in groups if gr[0]['s'] - 0.05 <= tm <= gr[-1]['e'] + 0.15), None)
        if cur:
            ga = ease((tm - cur[0]['s'] + 0.05) / 0.18)
            lines = wrap(d, ' '.join(x['w'] for x in cur), CAP, SW - 60)
            top = SB - len(lines) * 68 - 36 + int((1 - ga) * 20)
            d.rounded_rectangle((SL, top, SR, top + len(lines) * 68 + 36), radius=24, fill=PANEL + (int(235 * ga),))
            yy, idx = top + 18, 0
            for ln in lines:
                x = CX - d.textlength(ln, font=CAP) / 2
                for tok in ln.split():
                    wd = cur[idx]; idx += 1; tw = d.textlength(tok, font=CAP)
                    if wd['s'] <= tm <= wd['e'] + 0.05:
                        d.rounded_rectangle((x - 10, yy - 2, x + tw + 10, yy + 62), radius=12, fill=ORANGE + (255,))
                    text(lay, (x, yy), tok, CAP, INK, ga)
                    x += d.textlength(tok + ' ', font=CAP)
                yy += 68
        # tranziție între segmente: o bandă portocalie trece peste cadru
        for sg in segs[1:]:
            q = (tm - sg['t0'] + 0.25) / 0.5
            if 0 < q < 1:
                xa = int(-W + 2 * W * ease(q)); d.rectangle((xa, 0, xa + int(W * 0.35), H), fill=ORANGE + (230,))
        d.rectangle((0, H - 10, int(W * tm / total), H), fill=ORANGE + (255,))
        if not prof:
            im.alpha_composite(lay)
            return im.convert('RGB')
        # format pe canal: conținutul (coloana de 800 px, 300-1440) e scalat ca să umple zona sigură a canalului
        PW, PH = prof['size']; bx0, by0, bx1, by1 = prof['box']
        k = min((bx1 - bx0) / SW, (by1 - by0) / (SB - ST + 20))
        crop = lay.crop((0, ST - 10, W, SB + 10))
        crop = crop.resize((int(W * k), int((SB - ST + 20) * k)), Image.LANCZOS)
        out = Image.new('RGBA', (PW, PH), BG + (255,))
        out.alpha_composite(glow_rgba, (int(PW / 2 - 450 + 220 * math.sin(tm * 0.35)), int(PH * 0.45 - 450 + PH * 0.18 * math.sin(tm * 0.23 + 1))))
        out.alpha_composite(dots.crop((0, int(tm * 12) % 60, PW, int(tm * 12) % 60 + PH)) if PW <= W else dots)
        cx, cy = (bx0 + bx1) // 2, (by0 + by1) // 2
        out.alpha_composite(crop, (int(cx - crop.width / 2), int(cy - crop.height / 2)))
        ImageDraw.Draw(out).rectangle((0, PH - 10, int(PW * tm / total), PH), fill=ORANGE + (255,))
        return out.convert('RGB')

    if stills:
        for i_, t_ in enumerate(stills):
            frame(t_).save(pathlib.Path(dest).with_name(f'{pathlib.Path(dest).stem}-{i_}.png'))
        return
    fr = tmp / 'frames'; fr.mkdir(exist_ok=True)
    for f in range(int(total * FPS)):
        frame(f / FPS).save(fr / f'{f:05d}.png', compress_level=1)
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-framerate', str(FPS), '-i', str(fr / '%05d.png'), '-i', str(tmp / 'voice.wav'),
                    '-c:v', 'libx264', '-preset', os.environ.get('X264_PRESET', 'veryfast'), '-crf', os.environ.get('X264_CRF', '21'), '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '160k',
                    '-t', f'{total:.2f}', '-movflags', '+faststart', str(dest)], check=True)
    frame(segs[1]['t0'] + 3 if len(segs) > 2 else 2).save(dest.with_suffix('.jpg'), quality=85)


NUM = ['1️⃣', '2️⃣', '3️⃣', '4️⃣', '5️⃣', '6️⃣', '7️⃣']

# formatele pe canale, aprobate pe 27 noiembrie 2026: conținutul (coloana x 140–940, y 300–1440)
# e scalat și centrat în zona sigură a fiecărui canal
PROFILES = {
    'tiktok':  None,                                                   # A: TikTok și YouTube Shorts, 9:16 strict
    'reels':   {'size': (1080, 1920), 'box': (110, 230, 970, 1500)},   # B: Reels pe Instagram, 9:16, +7%
    'stories': {'size': (1080, 1920), 'box': (60, 250, 1020, 1650)},   # S: Stories pe Facebook și Instagram, +20%
    'square':  {'size': (1080, 1080), 'box': (60, 40, 1020, 1040)},    # F: postare pe peretele paginii de Facebook, 1:1
    'feed45':  {'size': (1080, 1350), 'box': (60, 45, 1020, 1305)},    # C: LinkedIn, 4:5, în engleză
}


def caption(segs, data, lang='ro', day=None, channel='fb'):
    news = [x for x in segs if x['kind'] == 'news']
    friday = bool(day and day.weekday() == 4)
    if lang == 'en':
        lines = [f'🗞️ Daily wrap-up | {data}', 'The tech and business stories that mattered in Romania today, in under two minutes:', '']
        lines += [f'{NUM[i]} {s["title"]}' for i, s in enumerate(news)]
        lines += ['', '👉 Full stories and sources: https://insider.gotech.world', '',
                  'See you on Monday with a new wrap-up. Have a great weekend!' if friday else 'See you tomorrow evening with a new wrap-up.',
                  '', '🎙️ Voice: ElevenLabs', '#technology #business #romania #gotechinsider']
        return '\n'.join(lines)
    lines = [f'🗞️ Wrap-up-ul zilei | {data}', '', f'Cele mai importante {len(news)} știri din tehnologie și business, în mai puțin de două minute:', '']
    lines += [f'{NUM[i]} {s["title"]}' for i, s in enumerate(news)]
    link = 'insider.gotech.world (link în bio)' if channel == 'ig' else 'insider.gotech.world'
    lines += ['', f'👉 Toate detaliile, cu surse, pe {link}', '',
              'Ne auzim luni, cu un nou wrap-up. Weekend frumos! ☕' if friday else 'Ne auzim mâine seară, cu un nou wrap-up. ☕',
              '', '🎙️ Voce: ElevenLabs', '#GoTechInsider #tehnologie #business #romania']
    return '\n'.join(lines)


def split_story(src, max_s=29.5):
    """Taie varianta pentru Stories în bucăți de cel mult 30 de secunde (limita Facebook)."""
    total = float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(src)],
                                 capture_output=True, text=True, check=True).stdout.strip())
    n = math.ceil(total / max_s); part = total / n; out = []
    for i in range(n):
        d = src.with_name(f'{src.stem}-{i + 1}.mp4')
        subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-ss', f'{i * part:.2f}', '-i', str(src), '-t', f'{part:.2f}',
                        '-c:v', 'libx264', '-preset', os.environ.get('X264_PRESET','veryfast'), '-crf', os.environ.get('X264_CRF','21'), '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '128k',
                        '-movflags', '+faststart', str(d)], check=True)
        out.append(d)
    src.unlink()
    return out


if __name__ == '__main__':
    args = sys.argv[1:]
    now = dt.datetime.now(TZ)
    DAY = dt.date.fromisoformat(args[args.index('--day') + 1]) if '--day' in args else now.date()
    if '--day' not in args and '--now' not in args and os.environ.get('GITHUB_EVENT_NAME') == 'schedule' and not ((17, 30) <= (now.hour, now.minute) <= (19, 59)):
        # GitHub pornește jobul programat cu întârzieri mari; acceptăm orice rulare între 17:30 și 19:59 (ora României)
        print(f'Ora locală e {now:%H:%M}; wrap-up-ul se generează între 17:30 și 20:00 (ora României).'); sys.exit(0)
    OUT.mkdir(exist_ok=True)
    dest = OUT / f'wrapup-{DAY.isoformat()}.mp4'
    en_only = '--en-only' in args
    if dest.exists() and '--force' not in args and not en_only:
        print(f'{dest.name} există deja.'); sys.exit(0)
    if not os.environ.get('ELEVENLABS_API_KEY'):
        print('::warning::Lipsește ELEVENLABS_API_KEY (secretul repo-ului); wrap-up-ul nu se poate genera.'); sys.exit(0)
    arts = pick(DAY)
    if len(arts) < 3:
        print(f'Prea puține articole pentru {DAY}: {len(arts)}.'); sys.exit(0)
    # stilul vizual: 'animat' (implicit, aprobat) sau 'static', prin variabila REEL_STYLE
    style = os.environ.get('REEL_STYLE') or 'animat'  # varianta animată, aprobată pe 27 noiembrie 2026
    draw = render_anim if style == 'animat' else render
    segs, data = build_script(DAY, arts)
    stem = f'wrapup-{DAY.isoformat()}'
    formats = {}
    idx_p = OUT / 'index.json'
    prev = next((x for x in (json.loads(idx_p.read_text()) if idx_p.exists() else []) if x['day'] == DAY.isoformat()), None)
    if en_only and not prev:
        print('::error::--en-only cere ca varianta în română să existe deja.'); sys.exit(1)
    if en_only:
        formats, total = dict(prev.get('formats') or {}), prev['duration']
    else:
        with tempfile.TemporaryDirectory() as td:
            tmp = pathlib.Path(td)
            words, total = voice(segs, tmp)
            draw(segs, words, total, data, tmp, dest, 'ro')
            formats['tiktok'] = f'reels/{dest.name}'
            if style == 'animat':
                for key in ('reels', 'stories', 'square'):
                    d = OUT / f'{stem}-{key}.mp4'
                    draw(segs, words, total, data, tmp, d, 'ro', prof=PROFILES[key])
                    formats[key] = [f'reels/{x.name}' for x in split_story(d)] if key == 'stories' else f'reels/{d.name}'
    # varianta în engleză, pentru LinkedIn (aceleași știri, traducerile lor, voce în engleză), format 4:5
    dest_en = OUT / f'{stem}-en.mp4'
    segs_en, data_en = build_script(DAY, to_en(arts), 'en')
    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        words_en, total_en = voice(segs_en, tmp, 'en')
        draw(segs_en, words_en, total_en, data_en, tmp, dest_en, 'en', **({'prof': PROFILES['feed45']} if style == 'animat' else {}))
    formats['linkedin'] = f'reels/{dest_en.name}'
    idx = json.loads(idx_p.read_text()) if idx_p.exists() else []
    if en_only:
        prev.update({'file_en': f'reels/{dest_en.name}', 'poster_en': f'reels/{dest_en.with_suffix(".jpg").name}', 'duration_en': round(total_en, 1),
                     'script_en': [s['text'] for s in segs_en], 'caption_en': caption(segs_en, data_en, 'en', day=DAY), 'formats': formats})
        idx = [prev if x['day'] == DAY.isoformat() else x for x in idx]
        idx_p.write_text(json.dumps(idx[:14], ensure_ascii=False, indent=1) + '\n')
        print(f'Gata: {dest_en.name}, {total_en:.1f} s (doar varianta în engleză)'); sys.exit(0)
    idx = [x for x in idx if x['day'] != DAY.isoformat()]
    idx.insert(0, {'day': DAY.isoformat(), 'file': f'reels/{dest.name}', 'poster': f'reels/{dest.with_suffix(".jpg").name}',
                   'duration': round(total, 1), 'created_at': dt.datetime.now(TZ).isoformat(timespec='seconds'),
                   'items': [{'slug': s['slug'], 'title': s['title']} for s in segs if s['kind'] == 'news'],
                   'script': [s['text'] for s in segs], 'caption': caption(segs, data, day=DAY), 'style': style,
                   'caption_ig': caption(segs, data, day=DAY, channel='ig'), 'formats': formats,
                   'file_en': f'reels/{dest_en.name}', 'poster_en': f'reels/{dest_en.with_suffix(".jpg").name}', 'duration_en': round(total_en, 1),
                   'script_en': [s['text'] for s in segs_en], 'caption_en': caption(segs_en, data_en, 'en', day=DAY)})
    # păstrăm clipurile din ultimele 14 zile
    for old in idx[14:]:
        fs = [old['file'], old.get('poster'), old.get('file_en'), old.get('poster_en')]
        for v in (old.get('formats') or {}).values():
            fs += v if isinstance(v, list) else [v]
        for f in set(fs):
            if f and (ROOT / f).exists(): (ROOT / f).unlink()
            if f and f.endswith('.mp4') and (ROOT / f).with_suffix('.jpg').exists(): (ROOT / f).with_suffix('.jpg').unlink()
    idx_p.write_text(json.dumps(idx[:14], ensure_ascii=False, indent=1) + '\n')
    print(f'Gata: {dest.name}, {total:.1f} s, {len(arts)} știri')
