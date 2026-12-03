# GoTech Insider: date publice despre firme

Workerii care aduc date publice despre firmele din România pentru modulul Firme din [GoTech Insider](https://insider.gotech.world).
Rulează pe GitHub Actions și salvează în baza de date prin funcții Supabase care acceptă doar tokenul OIDC al workflow-urilor
din acest repository, de pe `main`. Repository-ul nu conține chei sau parole; o copie a codului nu poate scrie date.

| Workflow | Sursa | Când |
|---|---|---|
| `firme-ro.yml` | ONRC, bilanțuri (data.gov.ro) | lunar |
| `onrc.yml` | ONRC, date suplimentare | săptămânal |
| `anaf-ro.yml` | ANAF, stare fiscală (activ/inactiv, TVA, e-Factura) | zilnic |
| `anaf-restante.yml` | ANAF, lista datornicilor (`data/anaf-restante/`) | la fiecare listă nouă |
| `fonduri-ue.yml` | proiecte cu fonduri europene | lunar |
| `osim-bopi.yml` | OSIM, mărci înregistrate (buletinele BOPI) | lunar |
| `web-all.yml` | site-urile oficiale ale firmelor (doar cele care afișează CUI-ul) | zilnic |
| `contacts.yml` | contacte generale și social media de pe site-ul oficial | zilnic |

Nu se preiau date despre persoane fizice.
