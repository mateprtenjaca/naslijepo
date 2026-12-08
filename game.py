"""Pravila igre Naslijepo (server provjerava svaki potez).

Sažetak pravila (ista logika je i u static/index.html za igru protiv računala):
- ploča 7 x 5, svaki igrač ima dva kruga i dva trokuta (c1, c2, t1, t2)
- prvi korak: postavljanje; lijevi blok 3x3 samo za bijele, desni samo za crne,
  rubni redovi i srednji stupac za sve
- dalje: svaka figura ostaje ili ide jedno polje (i dijagonalno); dvije figure iste boje
  nikad na istom polju; na osvojena polja se ne ulazi
- sudar istih oblika osvaja polje za bijelog, različitih za crnog; figure moraju izaći
- figura koja ostane na osvojenom polju se uklanja; dopušteni su samo potezi s najmanje uklonjenih
- figura u dijelu ploče gdje sudar više nije moguć ostaje na mjestu
- dio ploče bez sudara onoliko koraka koliko ima polja, ili ponovljeni raspored:
  izvanredni korak (po jedna figura sa svake strane, ostaje ili skače na protivničku)
- pobjeda s 18 polja; kad sudar više nije moguć, više polja pobjeđuje;
  neriješeno odlučuje završni dvoboj na dva polja
"""
import itertools
import secrets

NC, NR = 7, 5
N = NC * NR
K = ("c1", "c2", "t1", "t2")
COLS = "ABCDEFG"
GOAL = 18


def opp(c):
    return "B" if c == "W" else "W"


def lab(i):
    return COLS[i % NC] + str(NR - i // NC)


def nb(i):
    r, c = divmod(i, NC)
    out = []
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            R, C = r + dr, c + dc
            if 0 <= R < NR and 0 <= C < NC:
                out.append(R * NC + C)
    return out


def zone(i):
    """Početna zona polja: 'W' (samo bijeli), 'B' (samo crni) ili None (svi)."""
    r, c = divmod(i, NC)
    if 1 <= r <= 3 and c <= 2:
        return "W"
    if 1 <= r <= 3 and c >= 4:
        return "B"
    return None


def empty():
    return {k: None for k in K}


def favored(kw, kb):
    """Kome ide sudar bijele figure kw i crne kb."""
    return "W" if kw[0] == kb[0] else "B"


class Game:
    def __init__(self, code):
        self.code = code
        self.tokens = {}  # boja -> tajni token igrača
        self.rematch = set()
        self.tour = None  # kod turnira ako je ovo meč turnira
        self.names = {}  # boja -> ime igrača (samo u turniru)
        self.reset()

    def reset(self):
        self.step = 0
        self.phase = "move"  # move | pick | duel1 | duel2
        self.pos = {"W": empty(), "B": empty()}
        self.can = {}  # polje -> boja koja ga je osvojila
        self.score = {"W": 0, "B": 0}
        self.over = None
        self.log = []
        self.pend = {}
        self.hits = []
        self.last = []  # događaji zadnjeg koraka
        self.ex = []  # izvanredni korak: [{"sq": [...], "W": k|None, "B": k|None}]
        self.reg = {}  # ključ područja -> {"n": koraci bez sudara, "seen": [rasporedi]}
        self.duel = None  # {"W": 'c'|'t', "B": ..., "gw": bool, "gb": bool}
        self.rematch = set()

    # ---- igrači ----
    def seat(self, color):
        tok = secrets.token_urlsafe(16)
        self.tokens[color] = tok
        return tok

    def color_of(self, token):
        for c, t in self.tokens.items():
            if secrets.compare_digest(t, token or ""):
                return c
        return None

    @property
    def ready(self):
        return len(self.tokens) == 2

    # ---- područja igre ----
    def regions(self):
        seen, out = set(), []
        for s in range(N):
            if s in self.can or s in seen:
                continue
            comp, stack = [], [s]
            seen.add(s)
            while stack:
                x = stack.pop()
                comp.append(x)
                for y in nb(x):
                    if y not in self.can and y not in seen:
                        seen.add(y)
                        stack.append(y)
            out.append(sorted(comp))
        return out

    def reach(self, region):
        """Za svaku boju: figure koje mogu doći u područje (u njemu ili izlaze iz osvojenog polja do njega)."""
        rs = set(region)
        out = {"W": [], "B": []}
        for col in "WB":
            for k in K:
                p = self.pos[col][k]
                if p is None:
                    continue
                if p in rs or (p in self.can and any(y in rs for y in nb(p))):
                    out[col].append(k)
        return out

    def live(self, region):
        r = self.reach(region)
        return bool(r["W"]) and bool(r["B"])

    def ex_squares(self):
        out = set()
        for e in self.ex:
            for col in "WB":
                if e[col] is not None:
                    out.add(self.pos[col][e[col]])
        return out

    def ex_of(self, col, k):
        for e in self.ex:
            if e[col] == k and e[opp(col)] is not None:
                return e
        return None

    # ---- potezi ----
    def allowed(self, col, k):
        p = self.pos[col][k]
        if self.step == 0:
            return [i for i in range(N) if zone(i) != opp(col)]
        if p is None:
            return []
        e = self.ex_of(col, k)
        if e is not None:
            return [p, self.pos[opp(col)][e[opp(col)]]]
        bad = self.ex_squares()
        if p in self.can:
            return [i for i in nb(p) if i != p and i not in self.can and i not in bad] + [p]
        reg = next(r for r in self.regions() if p in r)
        if not self.live(reg):
            return [p]
        return [i for i in nb(p) if i not in self.can and i not in bad]

    def active(self, col):
        if self.step == 0:
            return list(K)
        return [k for k in K if self.pos[col][k] is not None]

    def removed(self, col, plan):
        return sum(1 for k in self.active(col)
                   if self.step > 0 and plan[k] == self.pos[col][k] and plan[k] in self.can)

    def min_removed(self, col):
        ks = self.active(col)
        best = None
        for combo in itertools.product(*[self.allowed(col, k) for k in ks]):
            if len(set(combo)) != len(combo):
                continue
            plan = dict(zip(ks, combo))
            r = sum(1 for k in ks if self.step > 0 and plan[k] == self.pos[col][k] and plan[k] in self.can)
            if best is None or r < best:
                best = r
                if best == 0:
                    break
        return best or 0

    def valid(self, col, plan):
        if not isinstance(plan, dict) or set(plan) != set(K):
            return False
        ks = self.active(col)
        for k in K:
            v = plan[k]
            if k not in ks:
                if v is not None:
                    return False
                continue
            if not isinstance(v, int) or isinstance(v, bool) or v not in self.allowed(col, k):
                return False
        vals = [plan[k] for k in ks]
        if len(set(vals)) != len(vals):
            return False
        return self.removed(col, plan) == self.min_removed(col)

    def needs(self, col):
        """Mora li igrač `col` nešto poslati u ovoj fazi."""
        if self.phase == "pick":
            return any(e[col] is None for e in self.ex)
        return True

    def submit(self, col, data):
        """Vraća None ako je u redu, inače kod greške (stranica ga prevodi)."""
        if self.over:
            return "over"
        if not self.ready:
            return "notjoined"
        if col in self.pend:
            return "sent"
        if not self.needs(col):
            return "illegal"
        ph = self.phase
        if ph == "move":
            if not self.valid(col, data):
                return "illegal"
            data = {k: data[k] for k in K}
        elif ph == "pick":
            if not isinstance(data, list) or len(data) != len(self.ex):
                return "illegal"
            for e, k in zip(self.ex, data):
                if e[col] is not None:
                    continue
                rs = set(e["sq"])
                if k not in K or self.pos[col][k] not in rs:
                    return "illegal"
        elif ph == "duel1":
            if data not in ("c", "t"):
                return "illegal"
        elif ph == "duel2":
            if not isinstance(data, bool):
                return "illegal"
        self.pend[col] = data
        if all(c in self.pend or not self.needs(c) for c in "WB"):
            {"move": self.resolve, "pick": self.resolve_pick,
             "duel1": self.resolve_duel1, "duel2": self.resolve_duel2}[ph]()
        return None

    # ---- otkrivanje ----
    def outcome(self, W, B):
        hits = []
        for kw in K:
            for kb in K:
                i = W[kw]
                if i is not None and i == B[kb] and i not in self.can:
                    hits.append({"i": i, "kw": kw, "kb": kb, "win": favored(kw, kb)})
        for e in self.ex:
            kw, kb = e["W"], e["B"]
            if W[kw] == B[kb]:
                continue
            win = opp(favored(kw, kb))  # pobjeđuje onaj tko je izbjegao nepovoljan sudar
            i = W[kw] if win == "W" else B[kb]
            hits.append({"i": i, "kw": kw, "kb": kb, "win": win, "x": 1})
        return hits

    def resolve(self):
        W, B = self.pend["W"], self.pend["B"]
        hits = self.outcome(W, B)
        rm = []
        new = {}
        for col, plan in (("W", W), ("B", B)):
            new[col] = {}
            for k in K:
                v = plan[k]
                if v is not None and self.step > 0 and v in self.can:
                    rm.append({"c": col, "k": k, "i": v})
                    v = None
                new[col][k] = v
        was_ex = bool(self.ex)
        self.pos = new
        self.hits = [x["i"] for x in hits]
        for x in hits:
            self.score[x["win"]] += 1
            self.can[x["i"]] = x["win"]
        self.step += 1
        self.pend = {}
        self.ex = []
        self.log.insert(0, {"s": self.step, "W": W, "B": B, "h": hits, "rm": rm, "x": was_ex})
        self.last = hits
        self.after_step()

    def after_step(self):
        w, b = self.score["W"], self.score["B"]
        if w >= GOAL or b >= GOAL:
            self.end("W" if w > b else "B", {"k": "reach"})
            return
        regs = [r for r in self.regions() if self.live(r)]
        if not regs:
            if w != b:
                self.end("W" if w > b else "B", {"k": "nocol"})
            else:
                self.phase = "duel1"
                self.duel = {}
                self.reg = {}
            return
        new_reg, trig = {}, []
        for r in regs:
            key = ",".join(map(str, r))
            rs = set(r)
            sig = "|".join(sorted(f"{col}{k[0]}{self.pos[col][k]}" for col in "WB" for k in K
                                  if self.pos[col][k] in rs))
            old = self.reg.get(key)
            if old is None:
                rec = {"n": 0, "seen": [sig]}
            else:
                rec = {"n": old["n"] + 1, "seen": old["seen"] + [sig]}
                if sig in old["seen"] or rec["n"] >= len(r):
                    trig.append(r)
            new_reg[key] = rec
        self.reg = new_reg
        for r in trig:
            rs = set(r)
            e = {"sq": r}
            ok = True
            for col in "WB":
                ks = [k for k in K if self.pos[col][k] in rs]
                if not ks:
                    ok = False
                e[col] = ks[0] if len(ks) == 1 else None
            if ok:
                self.ex.append(e)
        self.phase = "pick" if any(e[c] is None for e in self.ex for c in "WB") else "move"

    def ex_in(self):
        """Najmanji broj koraka bez sudara do izvanrednog koraka (za prikaz)."""
        best = None
        for key, rec in self.reg.items():
            left = len(key.split(",")) - rec["n"]
            if best is None or left < best:
                best = left
        return best

    def resolve_pick(self):
        for col in "WB":
            if col in self.pend:
                for e, k in zip(self.ex, self.pend[col]):
                    if e[col] is None:
                        e[col] = k
        self.pend = {}
        self.phase = "move"

    def resolve_duel1(self):
        self.duel = {"W": self.pend["W"], "B": self.pend["B"]}
        self.pend = {}
        self.phase = "duel2"

    def resolve_duel2(self):
        gw, gb = self.pend["W"], self.pend["B"]
        self.pend = {}
        d = self.duel
        d["gw"], d["gb"] = gw, gb
        # bijeli kreće s lijevog (0), crni s desnog (1); "go" = prijeđi na drugo polje
        sw, sb = (1 if gw else 0), (0 if gb else 1)
        fav = "W" if d["W"] == d["B"] else "B"
        win = fav if sw == sb else opp(fav)
        self.end(win, {"k": "duel", "hit": sw == sb})

    def end(self, win, why):
        self.over = {"win": win, "why": why}
        self.pend = {}

    def resign(self, col):
        if not self.over and self.ready:
            self.end(opp(col), {"k": "resign", "c": col})

    def view(self, col):
        """Stanje igre kako ga vidi igrač `col` (bez protivnikovog tajnog izbora)."""
        o = opp(col)
        # protivnikov izbor stoji u self.pend dok oba igrača ne odigraju, pa ga ovdje nema
        ex = [dict(e) for e in self.ex]
        duel = dict(self.duel) if self.duel is not None else None
        mine = self.pend.get(col)
        return {
            "code": self.code, "color": col, "ready": self.ready,
            "step": self.step, "phase": self.phase, "pos": self.pos,
            "can": {str(i): c for i, c in self.can.items()},
            "score": self.score, "over": self.over, "log": self.log,
            "hits": self.hits, "last": self.last,
            "ex": ex, "exin": self.ex_in(), "duel": duel,
            "mine": mine, "sent": col in self.pend,
            "needs": self.needs(col),
            "opp_sent": o in self.pend,
            "rematch": sorted(self.rematch),
            "tour": self.tour, "names": self.names,
        }
