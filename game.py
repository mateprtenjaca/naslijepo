"""Pravila igre Naslijepo (server provjerava svaki potez)."""
import secrets

NC, NR = 7, 5
N = NC * NR
K = ("c1", "c2", "t1", "t2")
COLS = "ABCDEFG"
NAME = {"W": "Bijeli", "B": "Crni"}
SH = {"c": "krug", "t": "trokut"}
SYM = {"c": "○", "t": "△"}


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


def empty():
    return {k: None for k in K}


class Game:
    def __init__(self, code):
        self.code = code
        self.tokens = {}  # boja -> tajni token igrača
        self.rematch = set()
        self.reset()

    def reset(self):
        self.step = 0
        self.pos = {"W": empty(), "B": empty()}
        self.can = {}  # polje -> boja koja ga je osvojila
        self.score = {"W": 0, "B": 0}
        self.over = None
        self.log = []
        self.pend = {}
        self.hits = []
        self.last = ""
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

    # ---- pravila ----
    def free(self):
        return N - len(self.can)

    def allowed(self, col, k):
        if self.step == 0:
            return [i for i in range(N) if i not in self.can]
        a = [i for i in nb(self.pos[col][k]) if i not in self.can]
        if not a:
            a = [i for i in range(N) if i not in self.can]
        return a

    def has_move(self, col):
        A = [self.allowed(col, k) for k in K]
        used = []

        def go(d):
            if d == 4:
                return True
            for i in A[d]:
                if i in used:
                    continue
                used.append(i)
                if go(d + 1):
                    return True
                used.pop()
            return False

        return go(0)

    def valid(self, col, plan):
        if not isinstance(plan, dict) or set(plan) != set(K):
            return False
        vals = [plan[k] for k in K]
        if not all(isinstance(v, int) and not isinstance(v, bool) for v in vals):
            return False
        if len(set(vals)) != 4:
            return False
        return all(plan[k] in self.allowed(col, k) for k in K)

    def submit(self, col, plan):
        """Vraća None ako je u redu, inače poruku o grešci."""
        if self.over:
            return "Igra je završena."
        if not self.ready:
            return "Protivnik se još nije pridružio."
        if col in self.pend:
            return "Potez je već poslan."
        if not self.valid(col, plan):
            return "Potez nije dopušten."
        self.pend[col] = {k: plan[k] for k in K}
        if len(self.pend) == 2:
            self.resolve()
        return None

    def resolve(self):
        W, B = self.pend["W"], self.pend["B"]
        hits = []
        for kw in K:
            for kb in K:
                if W[kw] == B[kb]:
                    hits.append({"i": W[kw], "kw": kw, "kb": kb,
                                 "win": "W" if kw[0] == kb[0] else "B"})
        self.pos = {"W": W, "B": B}
        self.hits = [x["i"] for x in hits]
        for x in hits:
            self.score[x["win"]] += 1
            self.can[x["i"]] = x["win"]
        self.step += 1
        self.pend = {}

        fmt = lambda p: " ".join(SYM[k[0]] + lab(p[k]) for k in K)
        parts = [f'sudar na {lab(x["i"])} ({SH[x["kw"][0]]} i {SH[x["kb"][0]]}): '
                 f'<span class="p">+1 {NAME[x["win"]].lower()}</span>' for x in hits]
        self.log.insert(0, f"Korak {self.step}. Bijeli {fmt(W)}, crni {fmt(B)}"
                           + ("; " + "; ".join(parts) if parts else ""))
        self.last = (" ".join(f'Sudar na {lab(x["i"])}: bod za '
                              f'{"bijelog" if x["win"] == "W" else "crnog"}.' for x in hits)
                     if hits else "Nema sudara.")

        f, w, b = self.free(), self.score["W"], self.score["B"]
        if w > b + f or b > w + f:
            self.end("W" if w > b else "B",
                     f"protivnik ga više ne može stići (preostalo sivih polja: {f})")
        elif not self.has_move("W") or not self.has_move("B"):
            d = w - b
            self.end("W" if d > 0 else "B" if d < 0 else None, "nema više mjesta za figure")

    def end(self, win, why):
        self.over = {"win": win, "why": why}
        self.pend = {}

    def resign(self, col):
        if not self.over and self.ready:
            self.end(opp(col), f"{NAME[col].lower()} je predao")

    def view(self, col):
        """Stanje igre kako ga vidi igrač `col` (bez protivnikovog tajnog poteza)."""
        return {
            "code": self.code, "color": col, "ready": self.ready,
            "step": self.step, "pos": self.pos,
            "can": {str(i): c for i, c in self.can.items()},
            "score": self.score, "over": self.over, "log": self.log,
            "hits": self.hits, "last": self.last,
            "mine": self.pend.get(col),
            "opp_sent": opp(col) in self.pend,
            "rematch": sorted(self.rematch),
        }
