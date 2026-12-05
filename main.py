"""Server za online igru Naslijepo.

Pokretanje lokalno:  uvicorn main:app --reload
Igre se čuvaju u memoriji, pa server mora raditi s jednim procesom (bez --workers).
"""
import json
import random
import string
import time
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

from game import Game, opp

app = FastAPI(title="Naslijepo")
INDEX = Path(__file__).parent / "static" / "index.html"
IDLE_LIMIT = 6 * 3600  # partija bez aktivnosti 6 sati se briše

games: dict[str, Game] = {}
socks: dict[str, dict[str, WebSocket]] = {}  # kod -> {boja: socket}
seen: dict[str, float] = {}


@app.api_route("/", methods=["GET", "HEAD"])
async def index():
    return FileResponse(INDEX)


@app.get("/healthz")
async def health():
    return {"ok": True, "games": len(games)}


def new_code():
    letters = "ABCDEFGHJKLMNPQRSTUVWXYZ"  # bez I i O da se ne brkaju s 1 i 0
    while True:
        code = "".join(random.choice(letters) for _ in range(4))
        if code not in games:
            return code


def cleanup():
    now = time.time()
    for code in [c for c, t in seen.items() if now - t > IDLE_LIMIT]:
        games.pop(code, None)
        socks.pop(code, None)
        seen.pop(code, None)


async def send(ws, data):
    try:
        await ws.send_text(json.dumps(data))
    except Exception:
        pass


async def broadcast(g: Game):
    for col, ws in list(socks.get(g.code, {}).items()):
        await send(ws, {"t": "state", "g": g.view(col),
                        "opp_online": opp(col) in socks.get(g.code, {})})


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

            elif t == "resign":
                g.resign(col)
                await broadcast(g)

            elif t == "rematch":
                if g.over:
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
