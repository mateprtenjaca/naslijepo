"""Turnir na ispadanje za Naslijepo (sve u memoriji, kao i partije).

- organizator napravi turnir i dobije kod; igrači se prijave imenom preko koda ili poveznice
- svatko dobije tajni token (preglednik ga pamti), pa se nakon ponovnog spajanja vraća na svoje mjesto
- organizator pokreće turnir: ždrijeb je nasumičan, a ako broj igrača nije potencija broja 2,
  neki igrači u prvom kolu dobiju slobodan prolaz (nikad dva slobodna prolaza u istom paru)
- svaki meč je obična partija (Game); boja je nasumična. Neriješenog nema jer kod izjednačenja
  odlučuje završni dvoboj, a predaja daje pobjedu protivniku
- tko izgubi, ispada; pobjednik ide u sljedeće kolo dok ne ostane jedan
- organizator može dodijeliti pobjedu u meču koji zapne (npr. igrač se ne pojavi)
"""
import random
import secrets
import time

MAX_PLAYERS = 64
NAME_LEN = 20


def clean_name(name):
    name = " ".join(str(name or "").split())[:NAME_LEN]
    return name


class Tournament:
    def __init__(self, code):
        self.code = code
        self.org = secrets.token_urlsafe(16)  # token organizatora
        self.players = {}  # id -> {"id", "name", "tok"}
        self.next_id = 1
        self.state = "lobby"  # lobby | run | done
        self.rounds = []  # kola: lista mečeva
        self.winner = None
        self.touched = time.time()

    # ---- igrači ----
    def add(self, name, tok=None):
        name = clean_name(name)
        if not name:
            return None, "noname"
        if self.state != "lobby":
            return None, "started"
        if len(self.players) >= MAX_PLAYERS:
            return None, "tfull"
        taken = {p["name"].lower() for p in self.players.values()}
        base, n = name, 2
        while name.lower() in taken:
            suf = f" {n}"
            name = base[:NAME_LEN - len(suf)] + suf
            n += 1
        pid = self.next_id
        self.next_id += 1
        tok = tok or secrets.token_urlsafe(16)
        self.players[pid] = {"id": pid, "name": name, "tok": tok}
        return self.players[pid], None

    def who(self, tok):
        """(id igrača ili None, je li organizator) za zadani token."""
        tok = tok or ""
        pid = None
        for p in self.players.values():
            if secrets.compare_digest(p["tok"], tok):
                pid = p["id"]
        return pid, secrets.compare_digest(self.org, tok)

    def remove(self, pid):
        if self.state == "lobby":
            self.players.pop(pid, None)

    # ---- ždrijeb i napredovanje ----
    def start(self, make_game):
        """make_game(t, r, i, a, b) napravi partiju za meč i vrati (kod, {id: token})."""
        if self.state != "lobby" or len(self.players) < 2:
            return False
        ids = list(self.players)
        random.shuffle(ids)
        size = 1
        while size < len(ids):
            size *= 2
        pairs = size // 2
        byes = size - len(ids)
        # slobodne prolaze raširimo po kosturu da se igrači s prolazom ne sretnu odmah
        bye_at = {(k * pairs) // byes for k in range(byes)} if byes else set()
        self.rounds = []
        n = pairs
        while n >= 1:
            self.rounds.append([{"a": None, "b": None, "w": None, "g": None, "tok": {},
                                 "sc": None, "how": None} for _ in range(n)])
            n //= 2
        it = iter(ids)
        for i, m in enumerate(self.rounds[0]):
            m["a"] = next(it)
            if i not in bye_at:
                m["b"] = next(it)
        self.state = "run"
        self.make_game = make_game
        for i, m in enumerate(self.rounds[0]):
            if m["b"] is None:
                self.decide(0, i, m["a"], "bye")
            else:
                self.open_match(0, i)
        self.touched = time.time()
        return True

    def open_match(self, r, i):
        m = self.rounds[r][i]
        m["g"], m["tok"] = self.make_game(self, r, i, m["a"], m["b"])

    def decide(self, r, i, w, how, sc=None):
        m = self.rounds[r][i]
        if m["w"] is not None:
            return
        m["w"], m["how"], m["sc"] = w, how, sc
        self.touched = time.time()
        if r + 1 == len(self.rounds):
            self.winner = w
            self.state = "done"
            return
        nxt = self.rounds[r + 1][i // 2]
        nxt["a" if i % 2 == 0 else "b"] = w
        if nxt["a"] is not None and nxt["b"] is not None:
            self.open_match(r + 1, i // 2)

    def find(self, gcode):
        for r, rnd in enumerate(self.rounds):
            for i, m in enumerate(rnd):
                if m["g"] == gcode:
                    return r, i
        return None

    def current(self, pid):
        """Igračev meč koji još nije odlučen (r, i) ili None."""
        for r, rnd in enumerate(self.rounds):
            for i, m in enumerate(rnd):
                if m["w"] is None and pid in (m["a"], m["b"]):
                    return r, i
        return None

    # ---- prikaz ----
    def view(self, pid, org, online, live):
        """live: kod partije -> {"sc": [a, b]} za mečeve u tijeku."""
        rounds = []
        for rnd in self.rounds:
            out = []
            for m in rnd:
                sc = m["sc"]
                if sc is None and m["w"] is None and m["g"] in live:
                    sc = live[m["g"]]
                out.append({"a": m["a"], "b": m["b"], "w": m["w"], "sc": sc, "how": m["how"],
                            "on": m["g"] is not None and m["w"] is None})
            rounds.append(out)
        mine = None
        if pid is not None and self.state == "run":
            cur = self.current(pid)
            if cur is not None:
                m = self.rounds[cur[0]][cur[1]]
                mine = {"r": cur[0], "i": cur[1]}
                if m["g"] is not None:
                    mine["g"] = m["g"]
                    mine["tok"] = m["tok"][pid]
        return {
            "code": self.code, "state": self.state, "me": pid, "org": org,
            "players": [{"id": p["id"], "name": p["name"], "on": p["id"] in online}
                        for p in self.players.values()],
            "rounds": rounds, "winner": self.winner, "mine": mine,
        }
