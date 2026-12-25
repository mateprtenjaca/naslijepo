"""Server za online igru Naslijepo.

Pokretanje lokalno:  uvicorn main:app --reload
Igre se čuvaju u memoriji, pa server mora raditi s jednim procesom (bez --workers).
"""
import json
import random
import string
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

from game import Game, opp
from tournament import Tournament

app = FastAPI(title="Naslijepo")
INDEX = Path(__file__).parent / "static" / "index.html"
IDLE_LIMIT = 6 * 3600  # partija bez aktivnosti 6 sati se briše
TOUR_IDLE = 24 * 3600  # turnir bez aktivnosti 24 sata se briše (zajedno s mečevima)

games: dict[str, Game] = {}
socks: dict[str, dict[str, WebSocket]] = {}  # kod -> {boja: socket}
seen: dict[str, float] = {}
tours: dict[str, Tournament] = {}
tsocks: dict[str, dict[WebSocket, str]] = {}  # kod turnira -> {socket: token}


@app.api_route("/", methods=["GET", "HEAD"])
async def index():
    return FileResponse(INDEX)


@app.get("/healthz")
async def health():
    return {"ok": True, "games": len(games), "tours": len(tours)}


# ---- brojač posjeta ----
ZAGREB = ZoneInfo("Europe/Zagreb")
ACTIVE = 75  # otvorena stranica se javlja svakih 30 s
VISIT_GAP = 30 * 60  # povratak nakon 30 min stanke je novi posjet
MAX_VISITORS = 20000
visitors: dict[str, float] = {}  # nasumični id preglednika -> zadnje javljanje
# shortcut: brojevi su u memoriji i kreću od nule kad se server ponovno pokrene, za trajne treba baza
visits = {"day": None, "n": 0}


def count_visit(vid, now):
    day = datetime.fromtimestamp(now, ZAGREB).date()
    if visits["day"] != day:
        visits.update(day=day, n=0)
    for v in [v for v, t in visitors.items() if now - t > VISIT_GAP]:
        del visitors[v]
    if vid in visitors or len(visitors) < MAX_VISITORS:
        if vid not in visitors:
            visits["n"] += 1
        visitors[vid] = now
    return {"active": sum(now - t <= ACTIVE for t in visitors.values()), "today": visits["n"]}


# broji samo stranica (JavaScript), pa UptimeRobot koji otvara "/" ne ulazi u posjete
@app.post("/visit")
async def visit(id: str = Query(min_length=8, max_length=40)):
    return count_visit(id, time.time())


def new_code():
    letters = "ABCDEFGHJKLMNPQRSTUVWXYZ"  # bez I i O da se ne brkaju s 1 i 0
    while True:
        code = "".join(random.choice(letters) for _ in range(4))
        if code not in games:
            return code


def new_tcode():
    letters = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    while True:
        code = "".join(random.choice(letters) for _ in range(5))  # 5 slova: ne miješa se s partijama
        if code not in tours:
            return code


def drop_game(code):
    games.pop(code, None)
    socks.pop(code, None)
    seen.pop(code, None)


def cleanup():
    now = time.time()
    for tc in [c for c, t in tours.items() if now - t.touched > TOUR_IDLE]:
        for code in [c for c, g in games.items() if g.tour == tc]:
            drop_game(code)
        tours.pop(tc, None)
        tsocks.pop(tc, None)
    for code in [c for c, t in seen.items() if now - t > IDLE_LIMIT]:
        g = games.get(code)
        if g is not None and g.tour in tours:
            continue  # meč turnira živi dok i turnir
        drop_game(code)


async def send(ws, data):
    try:
        await ws.send_text(json.dumps(data))
    except Exception:
        pass


async def broadcast(g: Game):
    for col, ws in list(socks.get(g.code, {}).items()):
        await send(ws, {"t": "state", "g": g.view(col),
                        "opp_online": opp(col) in socks.get(g.code, {})})


# ---- turnir ----
def make_game(t: Tournament, r, i, a, b):
    """Partija za meč turnira: boje nasumične, oba igrača već imaju mjesto (token)."""
    game = Game(new_code())
    game.tour = t.code
    ca = random.choice("WB")
    cols = {a: ca, b: opp(ca)}
    toks = {pid: game.seat(c) for pid, c in cols.items()}
    game.names = {c: t.players[pid]["name"] for pid, c in cols.items()}
    game.pids = {c: pid for pid, c in cols.items()}
    game.tour_step = 0
    games[game.code] = game
    seen[game.code] = time.time()
    return game.code, toks


def col_of(g: Game, pid):
    return next(c for c, p in g.pids.items() if p == pid)


def live_scores(t: Tournament):
    out = {}
    for rnd in t.rounds:
        for m in rnd:
            g = games.get(m["g"]) if m["g"] else None
            if g is not None and m["w"] is None:
                out[m["g"]] = [g.score[col_of(g, m["a"])], g.score[col_of(g, m["b"])]]
    return out


async def tbroadcast(t: Tournament):
    s = tsocks.get(t.code, {})
    online = {t.who(tok)[0] for tok in s.values()}
    live = live_scores(t)
    for ws, tok in list(s.items()):
        pid, org = t.who(tok)
        await send(ws, {"t": "tstate", "v": t.view(pid, org, online, live)})


async def tour_check(g: Game):
    """Poslije svake promjene meča: javi turniru pobjednika ili novi rezultat."""
    t = tours.get(g.tour) if g.tour else None
    if t is None:
        return
    t.touched = time.time()
    pos = t.find(g.code)
    if pos is None:
        return
    r, i = pos
    m = t.rounds[r][i]
    if g.over and m["w"] is None:
        w = g.pids[g.over["win"]]
        sc = [g.score[col_of(g, m["a"])], g.score[col_of(g, m["b"])]]
        k = g.over["why"]["k"]
        if k == "duel":  # +1 za završni dvoboj, kao na zaslonu kraja igre
            sc = [x + (1 if pid == w else 0) for x, pid in zip(sc, (m["a"], m["b"]))]
        t.decide(r, i, w, k if k in ("resign", "org") else "play", sc)
        await tbroadcast(t)
    elif g.step != g.tour_step:
        g.tour_step = g.step
        await tbroadcast(t)


@app.websocket("/tws")
async def tour_endpoint(ws: WebSocket):
    await ws.accept()
    t: Tournament | None = None
    tok: str | None = None

    async def attach(tour, token):
        nonlocal t, tok
        t, tok = tour, token
        tsocks.setdefault(tour.code, {})[ws] = token
        tour.touched = time.time()
        await send(ws, {"t": "tjoined", "code": tour.code, "token": token})
        await tbroadcast(tour)

    try:
        while True:
            try:
                msg = json.loads(await ws.receive_text())
                k = msg.get("t")
            except (ValueError, AttributeError):
                continue
            if k == "ping":
                await send(ws, {"t": "pong"})
                continue

            if t is None:
                if k == "tcreate":
                    cleanup()
                    tour = Tournament(new_tcode())
                    if msg.get("play", True):
                        _, err = tour.add(msg.get("name"), tok=tour.org)
                        if err:
                            await send(ws, {"t": "error", "code": err})
                            continue
                    tours[tour.code] = tour
                    await attach(tour, tour.org)
                elif k == "tjoin":
                    code = str(msg.get("code", "")).strip().upper()
                    tour = tours.get(code)
                    if tour is None:
                        await send(ws, {"t": "error", "code": "tnogame", "arg": code})
                        continue
                    p, err = tour.add(msg.get("name"))
                    if err:
                        await send(ws, {"t": "error", "code": err})
                        continue
                    await attach(tour, p["tok"])
                elif k == "trejoin":
                    tour = tours.get(str(msg.get("code", "")).upper())
                    pid, org = tour.who(msg.get("token")) if tour else (None, False)
                    if pid is None and not org:
                        await send(ws, {"t": "tgone", "code": "tgone"})
                    else:
                        await attach(tour, msg.get("token"))
                continue

            pid, org = t.who(tok)
            if pid is None and not org:  # uklonjen iz turnira
                await send(ws, {"t": "tgone", "code": "tkicked"})
                break
            t.touched = time.time()
            if k == "tstart" and org:
                if t.start(make_game):
                    await tbroadcast(t)
                else:
                    await send(ws, {"t": "error", "code": "tfew"})
            elif k == "tkick" and org and t.state == "lobby":
                victim = msg.get("id")
                vp = t.players.get(victim)
                if vp is not None and vp["tok"] != t.org:
                    t.remove(victim)
                    for w2, tk in list(tsocks.get(t.code, {}).items()):
                        if tk == vp["tok"]:
                            await send(w2, {"t": "tgone", "code": "tkicked"})
                            tsocks[t.code].pop(w2, None)
                    await tbroadcast(t)
            elif k == "tleave" and t.state == "lobby":
                if org:  # organizator odustaje: turnir se briše
                    for w2 in list(tsocks.get(t.code, {})):
                        if w2 is not ws:
                            await send(w2, {"t": "tgone", "code": "tcancel"})
                    tours.pop(t.code, None)
                    tsocks.pop(t.code, None)
                else:
                    t.remove(pid)
                    tsocks.get(t.code, {}).pop(ws, None)
                    await tbroadcast(t)
                t = None
                break
            elif k == "taward" and org and t.state == "run":
                try:
                    r, i, w = int(msg.get("r")), int(msg.get("i")), int(msg.get("w"))
                    m = t.rounds[r][i]
                except (TypeError, ValueError, IndexError):
                    continue
                if m["w"] is not None or m["g"] is None or w not in (m["a"], m["b"]):
                    continue
                g = games.get(m["g"])
                if g is not None and not g.over:
                    g.end(col_of(g, w), {"k": "org"})
                    await broadcast(g)
                    await tour_check(g)
                else:
                    t.decide(r, i, w, "org")
                    await tbroadcast(t)
    except WebSocketDisconnect:
        pass
    finally:
        if t is not None and t.code in tsocks:
            tsocks[t.code].pop(ws, None)
            await tbroadcast(t)


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    g: Game | None = None
    tok: str | None = None  # boja se mijenja u revanšu, pa je pamtimo preko tokena

    async def attach(game, color, token):
        nonlocal g, tok
        g, tok = game, token
        old = socks.setdefault(game.code, {}).get(color)
        if old is not None and old is not ws:
            await send(old, {"t": "kicked", "code": "kicked"})
            try:
                await old.close()
            except Exception:
                pass
        socks[game.code][color] = ws
        seen[game.code] = time.time()
        await send(ws, {"t": "joined", "code": game.code, "color": color, "token": token})
        await broadcast(game)

    try:
        while True:
            try:
                msg = json.loads(await ws.receive_text())
                t = msg.get("t")
            except (ValueError, AttributeError):
                continue

            if t == "ping":
                await send(ws, {"t": "pong"})
                continue

            if t == "create" and g is None:
                cleanup()
                game = Game(new_code())
                games[game.code] = game
                color = random.choice("WB")  # boja za onoga tko napravi partiju je nasumična
                await attach(game, color, game.seat(color))

            elif t == "join" and g is None:
                code = str(msg.get("code", "")).strip().upper()
                game = games.get(code)
                if game is None:
                    await send(ws, {"t": "error", "code": "nogame", "arg": code})
                elif game.ready:
                    await send(ws, {"t": "error", "code": "full"})
                else:
                    color = opp(next(iter(game.tokens)))
                    await attach(game, color, game.seat(color))

            elif t == "rejoin" and g is None:
                game = games.get(str(msg.get("code", "")).upper())
                color = game.color_of(msg.get("token")) if game else None
                if color is None:
                    await send(ws, {"t": "gone", "code": "gone"})
                else:
                    await attach(game, color, game.tokens[color])

            elif g is None:
                await send(ws, {"t": "error", "code": "notin"})
                continue

            if g is None:  # npr. kriv kod: greška je poslana, čekamo novi pokušaj
                continue
            col = g.color_of(tok)
            if col is None:
                continue
            elif t == "move":
                err = g.submit(col, msg.get("plan"))
                seen[g.code] = time.time()
                if err:
                    await send(ws, {"t": "error", "code": err})
                await broadcast(g)
                await tour_check(g)

            elif t == "resign":
                g.resign(col)
                await broadcast(g)
                await tour_check(g)

            elif t == "rematch":
                if g.over and not g.tour:  # u turniru nema revanša
                    g.rematch.add(col)
                    if len(g.rematch) == 2:
                        # revanš: igrači zamijene boje
                        g.tokens = {opp(c): tok for c, tok in g.tokens.items()}
                        s = socks.get(g.code, {})
                        socks[g.code] = {opp(c): w for c, w in s.items()}
                        g.reset()
                        for c, w in socks[g.code].items():
                            await send(w, {"t": "joined", "code": g.code, "color": c,
                                           "token": g.tokens[c]})
                    await broadcast(g)

            elif t == "leave":
                break
    except WebSocketDisconnect:
        pass
    finally:
        if g is not None:
            # boja se mogla promijeniti revanšom, pa tražimo ovaj socket
            s = socks.get(g.code, {})
            for c, w in list(s.items()):
                if w is ws:
                    del s[c]
            await broadcast(g)
