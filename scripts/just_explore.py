"""Verificare manuală: API-ul public portalquery.just.ro (dosare în instanță) răspunde din GitHub Actions? Ce întoarce?"""
import re, time, urllib.request
U = 'https://portalquery.just.ro/query.asmx'


def q(name, start, stop, op='CautareDosare2'):
    body = f'''<?xml version="1.0" encoding="utf-8"?><soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>
<{op} xmlns="portalquery.just.ro"><numeParte>{name}</numeParte><dataStart>{start}T00:00:00</dataStart><dataStop>{stop}T00:00:00</dataStop></{op}></soap:Body></soap:Envelope>'''
    r = urllib.request.Request(U, data=body.encode(), headers={'Content-Type': 'text/xml; charset=utf-8', 'SOAPAction': f'"portalquery.just.ro/{op}"'})
    t0 = time.time()
    x = urllib.request.urlopen(r, timeout=120).read().decode('utf-8', 'ignore')
    return x, time.time() - t0


for name, a, b in [('DEDEMAN', '2025-01-01', '2025-02-01'), ('DEDEMAN SRL', '2020-01-01', '2026-12-01'), ('ALTEX ROMANIA', '2024-01-01', '2026-12-01')]:
    try:
        x, dt = q(name, a, b)
        n = x.count('<Dosar>')
        print(name, a, b, 'dosare', n, 'sec', round(dt, 1), len(x))
        print(x[:1500].replace('\n', ' '))
        print('nume parti:', re.findall(r'<nume>([^<]+)</nume>', x)[:20])
        print('obiecte:', re.findall(r'<obiect>([^<]+)</obiect>', x)[:8], 'calitati:', sorted(set(re.findall(r'<calitateParte>([^<]+)</calitateParte>', x)))[:15])
    except Exception as e:
        print(name, 'EROARE', e)
