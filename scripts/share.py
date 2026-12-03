#!/usr/bin/env python3
"""Imagini de share pentru fiecare articol publicat (RO și EN), cu titlul, tema și logo-ul.

- share/<slug>.jpg      1200x630, pentru LinkedIn, Facebook, X, WhatsApp (og:image)
- share/<slug>-4x3.jpg  1200x900, variantă pentru Google Discover și Știri de top
- share/<slug>-1x1.jpg  1200x1200, variantă pătrată pentru Google

Infograficul articolului (16:9) rămâne prima imagine din datele structurate.
Rulează din GitHub Actions (.github/workflows/stories.yml) sau local: python3 scripts/share.py [--force] [--only slug]
"""
import html, json, pathlib, subprocess, sys, tempfile, urllib.request
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from stories import ROOT, SB_URL, SB_KEY, SITE, MON, TOPIC_EN, chrome, font_css

OUT = ROOT / 'share'
SIZES = {'': (1200, 630), '-4x3': (1200, 900), '-1x1': (1200, 1200)}


def articles():
    url = (f"{SB_URL}/rest/v1/articles?select=slug,lang,title,topic,format,published_at,image_url"
           f"&status=eq.Publicat&lang=in.(RO,EN)&order=published_at.desc&limit=2000")
    req = urllib.request.Request(url, headers={'apikey': SB_KEY, 'Authorization': f'Bearer {SB_KEY}'})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def card(a, w, h):
    lang = a['lang']
    t = a['title'].strip()
    n = len(t)
    base = 68 if h == 630 else 84 if h == 900 else 96
    fs = base if n <= 70 else int(base * .88) if n <= 100 else int(base * .76) if n <= 130 else int(base * .66)
    y, m, d = a['published_at'][:10].split('-')
    date = f"{int(d)} {MON[lang][int(m) - 1]} {y}"
    topic = a['topic'] if lang == 'RO' else TOPIC_EN.get(a['topic'], a['topic'])
    logo = (ROOT / 'gotech-insider-logo-dark.svg').resolve()
    pad = 80 if h == 630 else 96
    return f"""<!doctype html><meta charset=utf-8><style>{font_css()}
html,body{{margin:0;width:{w}px;height:{h}px;background:#000;color:#fff;overflow:hidden}}
.edge{{position:absolute;left:0;top:0;bottom:0;width:14px;background:#F05521}}
.pat{{position:absolute;right:{pad}px;top:{pad - 8}px;width:150px;height:96px;background:radial-gradient(circle,#F05521 2.5px,transparent 3.5px) 0 0/24px 24px;opacity:.65}}
.w{{position:absolute;left:{pad + 14}px;right:{pad}px;top:{pad}px;bottom:{pad + 70}px;display:flex;flex-direction:column;justify-content:center}}
.k{{font:700 30px/1.2 On;color:#F05521}}.k span{{color:#9a9aa0;font-weight:500;margin-left:16px}}
.bar{{width:90px;height:8px;background:#F05521;margin:28px 0 30px}}
h1{{font:700 {fs}px/1.1 Lit;margin:0;letter-spacing:-.5px;display:-webkit-box;-webkit-line-clamp:{4 if h == 630 else 6};-webkit-box-orient:vertical;overflow:hidden}}
.f{{position:absolute;left:{pad + 14}px;right:{pad}px;bottom:{pad - 20}px;display:flex;align-items:center;justify-content:space-between}}
.f img{{height:40px}}.u{{font:500 24px On;color:#9a9aa0}}
</style><div class=edge></div><div class=pat></div>
<div class=w><div class=k>{html.escape(topic or '')}<span>{date}</span></div><div class=bar></div><h1>{html.escape(t)}</h1></div>
<div class=f><img src="file://{logo}"><div class=u>{SITE}</div></div>"""


def main():
    force = '--force' in sys.argv
    only = sys.argv[sys.argv.index('--only') + 1] if '--only' in sys.argv else None
    OUT.mkdir(exist_ok=True)
    ch = chrome()
    done = 0
    with tempfile.TemporaryDirectory() as tmp:
        for a in articles():
            if only and a['slug'] != only:
                continue
            for suf, (w, h) in SIZES.items():
                jpg = OUT / f"{a['slug']}{suf}.jpg"
                if jpg.exists() and not force:
                    continue
                page = pathlib.Path(tmp) / 'c.html'
                png = pathlib.Path(tmp) / 'c.png'
                page.write_text(card(a, w, h), encoding='utf-8')
                subprocess.run([ch, '--headless=new', '--no-sandbox', '--disable-gpu', '--hide-scrollbars', '--allow-file-access-from-files',
                                f'--window-size={w},{h}', '--virtual-time-budget=3000', f'--screenshot={png}', f'file://{page}'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
                Image.open(png).convert('RGB').save(jpg, 'JPEG', quality=84, optimize=True, progressive=True)
                done += 1
            print('share', a['slug'])
    print(f'{done} imagini noi')


if __name__ == '__main__':
    main()
