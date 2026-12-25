# Naslijepo online: upute

Ovo je Python server (FastAPI) koji služi stranicu igre i vodi online partije za dva igrača preko WebSocketa. Server čuva partije, prima tajne poteze oba igrača, provjerava jesu li dopušteni i otkriva ih tek kad su oba stigla. Igra protiv računala i dalje radi kao prije.

## Datoteke

| Datoteka | Što radi |
|---|---|
| `main.py` | Server: stranica, WebSocket `/ws`, stvaranje i pridruživanje partijama, revanš |
| `game.py` | Pravila igre (provjera poteza, sudari, bodovi, kraj) |
| `tournament.py` | Turnir na ispadanje (prijave, ždrijeb, kola); WebSocket `/tws` u `main.py` |
| `static/index.html` | Stranica igre (protiv računala + online) |
| `requirements.txt` | Python paketi |
| `render.yaml`, `.python-version` | Postavke za Render |

## 1. Pokreni lokalno (probaj prije objave)

Treba ti Python 3.11 ili noviji.

```bash
cd naslijepo
python -m venv .venv
# Windows:  .venv\Scripts\activate
# Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload
```

Otvori http://localhost:8000 u dva prozora (ili jedan običan i jedan privatni). U prvom: **Igraj → Online → Napravi partiju**. U drugom upiši kod i klikni **Pridruži se**.

Turnir: **Turnir → Napravi turnir** u jednom prozoru, a u ostalima upiši kod od 5 slova i ime. Turniri se, kao i partije, čuvaju u memoriji servera, pa se gube ako se server ponovno pokrene (npr. nakon nove objave).

Da bi igrao s nekim na istoj Wi-Fi mreži, pokreni `uvicorn main:app --host 0.0.0.0` i neka on otvori `http://TVOJA-IP-ADRESA:8000`.

## 2. Stavi kod na GitHub

1. Napravi račun na https://github.com ako ga nemaš.
2. Klikni **New repository**, nazovi ga npr. `naslijepo`, ostavi ga praznog i klikni **Create repository**.
3. U mapi s ovim datotekama:

```bash
git init
git add .
git commit -m "Naslijepo online"
git branch -M main
git remote add origin https://github.com/TVOJE-IME/naslijepo.git
git push -u origin main
```

(Možeš i bez naredbi: na stranici repozitorija klikni **uploading an existing file** i povuci sve datoteke, uključujući mapu `static`.)

## 3. Objavi na Renderu (besplatno)

1. Napravi račun na https://render.com (najlakše prijavom preko GitHuba).
2. **New + → Blueprint**, izaberi repozitorij `naslijepo`. Render pročita `render.yaml` i sam sve postavi. Klikni **Apply**.
   - Ako radije ručno: **New + → Web Service**, izaberi repozitorij, pa upiši:
     - Runtime: **Python**
     - Build Command: `pip install -r requirements.txt`
     - Start Command: `uvicorn main:app --host 0.0.0.0 --port $PORT`
     - Instance Type: **Free**
3. Nakon par minuta dobiješ adresu tipa `https://naslijepo.onrender.com`. To je tvoja igra: pošalji je prijatelju.

Svaki novi `git push` na GitHub automatski ponovno objavi igru.

## Dobro je znati

- **Besplatni Render "zaspi"** nakon 15 minuta bez posjeta. Prvo otvaranje nakon toga traje oko minutu. Dok se igra, server je budan.
- **Partije su u memoriji servera.** Kad se server ponovno pokrene (nova objava ili buđenje), nedovršene partije nestaju. Za igru s prijateljem to je u redu; ako jednom poželiš trajne partije i rang listu, dodaje se baza (npr. SQLite ili Postgres).
- **Brojač posjeta** (naslovni zaslon) također je u memoriji: broj današnjih posjeta kreće od nule u ponoć i kad se server ponovno pokrene. Isti preglednik ponovno se broji tek nakon 30 minuta stanke.
- Pokreći server samo s **jednim procesom** (bez `--workers`), jer su partije u memoriji.
- Ako se veza prekine (npr. mobitel izgubi signal), stranica se sama ponovno spoji u istu partiju. Isto vrijedi ako osvježiš stranicu.
- Kod partije su 4 slova. Prijatelj se može pridružiti i preko poveznice `https://tvoja-adresa/?p=KOD` (gumb **Kopiraj poveznicu**).
- Revanš: oba igrača kliknu **Revanš**, boje se zamijene.
