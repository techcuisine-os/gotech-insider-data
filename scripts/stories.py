#!/usr/bin/env python3
"""Carduri de story (1080x1920) pentru fiecare articol publicat, în română și engleză.

Citește articolele publicate din Supabase, randează cu Chrome headless cardurile care lipsesc
și le salvează în stories/<slug>.png, plus stories/index.json cu lista lor.
Rulează din GitHub Actions (.github/workflows/stories.yml) sau local: python3 scripts/stories.py [--force] [--only slug]
"""
import html, json, os, pathlib, subprocess, sys, tempfile, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / 'stories'
FONTS = ROOT / 'scripts' / 'fonts'
SB_URL = 'https://xubjpmanwcldkhkdzqfs.supabase.co'
SB_KEY = 'sb_publishable_J7Z2tH44cFh1NqgA_C-R8A_iv9oS166'
SITE = os.environ.get('SITE_URL', 'insider.gotech.world')
MON = {'RO': ['ian', 'feb', 'mar', 'apr', 'mai', 'iun', 'iul', 'aug', 'sep', 'oct', 'nov', 'dec'],
       'EN': ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']}
CTA = {'RO': 'Citește articolul complet', 'EN': 'Read the full story'}
TOPIC_EN = {'Companii și digitalizare': 'Companies & digital', 'Bani și investiții': 'Money & investment', 'Stat digital': 'Digital state',
            'Securitate': 'Security'}


def chrome():
    for c in ('google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser'):
        if subprocess.run(['which', c], capture_output=True).returncode == 0:
            return c
    sys.exit('Chrome nu e instalat')


def articles():
    url = (f"{SB_URL}/rest/v1/articles?select=slug,lang,title,dek,summary,topic,format,published_at"
           f"&status=eq.Publicat&lang=in.(RO,EN)&order=published_at.desc&limit=1000")
    req = urllib.request.Request(url, headers={'apikey': SB_KEY, 'Authorization': f'Bearer {SB_KEY}'})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def font_css():
    faces = []
    for fam, file, w, rng in [
        ('Lit', 'literata-latin-700', 700, 'U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+2000-206F,U+20AC,U+2122,U+2212'),
        ('Lit', 'literata-latin-ext-700', 700, 'U+0100-02AF,U+0218-021B,U+1E00-1EFF,U+2020,U+20A0-20AB,U+20AD-20CF,U+2C60-2C7F,U+A720-A7FF'),
        ('On', 'onest-latin-500', 500, 'U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+2000-206F,U+20AC,U+2122,U+2212'),
        ('On', 'onest-latin-ext-500', 500, 'U+0100-02AF,U+0218-021B,U+1E00-1EFF,U+2020,U+20A0-20AB,U+20AD-20CF,U+2C60-2C7F,U+A720-A7FF'),
        ('On', 'onest-latin-700', 700, 'U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+2000-206F,U+20AC,U+2122,U+2212'),
        ('On', 'onest-latin-ext-700', 700, 'U+0100-02AF,U+0218-021B,U+1E00-1EFF,U+2020,U+20A0-20AB,U+20AD-20CF,U+2C60-2C7F,U+A720-A7FF')]:
        faces.append(f"@font-face{{font-family:{fam};font-weight:{w};src:url('file://{FONTS}/{file}-normal.woff2');unicode-range:{rng}}}")
    return ''.join(faces)


def card(a):
    lang = a['lang']
    t = a['title'].strip()
    n = len(t)
    fs = 96 if n <= 60 else 86 if n <= 85 else 76 if n <= 110 else 66 if n <= 140 else 58
    first = next((l.strip(' -•') for l in (a.get('summary') or '').split('\n') if l.strip()), '') or (a.get('dek') or '')
    y, m, d = a['published_at'][:10].split('-')
    date = f"{int(d)} {MON[lang][int(m) - 1]} {y}"
    topic = a['topic'] if lang == 'RO' else TOPIC_EN.get(a['topic'], a['topic'])
    logo = (ROOT / 'gotech-insider-logo-dark.svg').resolve()
    return f"""<!doctype html><meta charset=utf-8><style>{font_css()}
html,body{{margin:0;width:1080px;height:1920px;background:#000;color:#fff;overflow:hidden}}
.pat{{position:absolute;right:84px;top:230px;width:190px;height:120px;background:radial-gradient(circle,#F05521 2.5px,transparent 3.5px) 0 0/24px 24px;opacity:.7}}
.w{{position:absolute;left:96px;right:96px;top:420px;bottom:420px;display:flex;flex-direction:column;justify-content:center}}
.k{{font:700 36px/1.2 On;color:#F05521;letter-spacing:.2px}}.k span{{color:#9a9aa0;font-weight:500;margin-left:18px}}
.bar{{width:110px;height:10px;background:#F05521;margin:40px 0 46px}}
h1{{font:700 {fs}px/1.1 Lit;margin:0;letter-spacing:-1px}}
p{{font:500 40px/1.38 On;color:#c9c9ce;margin:54px 0 0}}
.f{{position:absolute;left:96px;right:96px;bottom:330px;display:flex;align-items:center;justify-content:space-between}}
.f img{{height:52px}}.cta{{font:700 30px On;color:#fff;border:2px solid #F05521;border-radius:100px;padding:18px 30px}}
.u{{position:absolute;left:96px;bottom:270px;font:500 28px On;color:#9a9aa0}}
</style><div class=pat></div><div class=w><div class=k>{html.escape(topic)}<span>{date}</span></div><div class=bar></div>
<h1>{html.escape(t)}</h1>{f'<p>{html.escape(first)}</p>' if first else ''}</div>
<div class=f><img src="file://{logo}"><div class=cta>{CTA[lang]}</div></div><div class=u>{SITE}</div>"""


def main():
    force = '--force' in sys.argv
    only = sys.argv[sys.argv.index('--only') + 1] if '--only' in sys.argv else None
    OUT.mkdir(exist_ok=True)
    ch = chrome()
    arts = articles()
    done = 0
    with tempfile.TemporaryDirectory() as tmp:
        for a in arts:
            if only and a['slug'] != only:
                continue
            png = OUT / f"{a['slug']}.png"
            if png.exists() and not force:
                continue
            page = pathlib.Path(tmp) / 'c.html'
            page.write_text(card(a), encoding='utf-8')
            subprocess.run([ch, '--headless=new', '--no-sandbox', '--disable-gpu', '--hide-scrollbars', '--allow-file-access-from-files',
                            '--window-size=1080,1920', '--virtual-time-budget=3000', f'--screenshot={png}', f'file://{page}'],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
            done += 1
            print('story', a['slug'])
    idx = [{'slug': a['slug'], 'lang': a['lang'], 'title': a['title'], 'published_at': a['published_at'], 'file': f"stories/{a['slug']}.png"}
           for a in arts if (OUT / f"{a['slug']}.png").exists()]
    (OUT / 'index.json').write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'{done} carduri noi, {len(idx)} în total')


if __name__ == '__main__':
    main()
