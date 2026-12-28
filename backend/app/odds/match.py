"""Links a feed's game and player names to ours. A doubtful match is left unlinked, never guessed: a line attached to the
wrong player would look like value."""
import re
import unicodedata
from datetime import timedelta

from sqlalchemy import select

from ..core.module import local_date
from ..models import Game, Player, Team

SUFFIX = {"jr", "sr", "ii", "iii", "iv", "v"}
SHORT = [{"matt", "matthew"}, {"mike", "michael"}, {"chris", "christopher"}, {"josh", "joshua"}, {"cam", "cameron"}, {"nick", "nic", "nicholas", "nicolas"}, {"alex", "alexander"}, {"dan", "danny", "daniel"},
         {"gabe", "gabriel"}, {"ben", "benjamin"}, {"jon", "jonathan"}, {"will", "william", "bill"}, {"rob", "bob", "bobby", "robert"}, {"joe", "joseph"}, {"sam", "samuel"}, {"tim", "timothy"}, {"tony", "anthony"},
         {"zach", "zack", "zachary"}, {"pat", "patrick"}, {"ken", "kenny", "kenneth"}, {"jake", "jacob"}, {"drew", "andrew"}, {"greg", "gregory"}, {"jeff", "jeffrey"}, {"steve", "steven", "stephen"}, {"max", "maxwell", "maxime"}, {"kc", "kevin"}]
SAME = {"los angeles": "la", "saint": "st", "state": "st"}


def norm(name: str) -> str:
    t = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower().replace("'", "").replace(".", "")
    t = re.sub(r"[^a-z0-9]+", " ", t).strip()
    for a, b in SAME.items():
        t = re.sub(rf"\b{a}\b", b, t)
    return t


def person(name: str) -> str:
    w = norm(re.sub(r"\s*\([A-Z]{2,4}\)\s*$", "", name or "")).split()  # Bovada writes "Devin Booker (PHX)"
    while len(w) > 2 and w[-1] in SUFFIX:  # only at the end: the V in "V. Hedman" is a first name
        w.pop()
    while len(w) > 2 and len(w[0]) == 1 and len(w[1]) == 1:  # "P. J. Washington" and "PJ Washington"
        w[:2] = [w[0] + w[1]]
    return " ".join(w)


class Matcher:
    def __init__(self, s, lid: str):
        self.s, self.lid = s, lid
        teams = list(s.scalars(select(Team).where(Team.league_id == lid)))
        self.full = {norm(t.name): t.id for t in teams}
        last: dict[str, set] = {}
        for t in teams:
            if norm(t.name):
                last.setdefault(norm(t.name).split()[-1], set()).add(t.id)
        self.nick = {k: next(iter(v)) for k, v in last.items() if len(v) == 1}  # "sox" names two teams, so it names none
        self.rosters: dict[str, list] = {}

    def team(self, name: str) -> str | None:
        n = norm(name)
        return self.full.get(n) or (self.nick.get(n.split()[-1]) if n else None)

    def game(self, home: str, away: str, start) -> Game | None:
        a, b = self.team(home), self.team(away)
        if not a or not b or a == b:
            return None
        gs = self.s.scalars(select(Game).where(Game.league_id == self.lid, Game.home_id.in_((a, b)), Game.away_id.in_((a, b)),
                                               Game.game_date.between(local_date(start - timedelta(days=1)), local_date(start + timedelta(days=1)))))
        near = [(abs((g.start_time - start).total_seconds()) if g.start_time else 40000, g) for g in gs]
        near = [x for x in near if x[0] <= 12 * 3600]
        return min(near, key=lambda x: x[0])[1] if near else None

    def _roster(self, tid):
        if tid not in self.rosters:
            self.rosters[tid] = [(person(p.name), p) for p in self.s.scalars(select(Player).where(Player.team_id == tid, Player.active))]
        return self.rosters[tid]

    def player(self, game: Game, name: str) -> Player | None:
        n, both = person(name), self._roster(game.home_id) + self._roster(game.away_id)
        hit = [p for k, p in both if k == n]
        if not hit and " " in n:
            f, rest = n.split(" ", 1)
            hit = [p for k, p in both if " " in k and k.split(" ", 1)[1] == rest and any({f, k.split(" ", 1)[0]} <= g for g in SHORT)]
        if not hit and " " in n:  # some sources publish "P. Dubois" for Pierre-Luc Dubois
            hit = [p for k, p in both if " " in k and k.split(" ", 1)[0] == n[0] and n.endswith(" " + k.split(" ", 1)[1])]
        if not hit and " " in n:  # or the feed does
            hit = [p for k, p in both if " " in k and k.split(" ", 1)[1] == rest and len(f) == 1 and k[0] == f]
        if not hit and " " in n and len(f) > 2:  # "Chig" for Chigoziem, and "Jacory Merritt" for Jacory Croskey-Merritt
            w = n.split()
            hit = [p for k, p in both if " " in k and ((k.split(" ", 1)[1] == rest and len(k.split(" ", 1)[0]) > 2 and (f.startswith(k.split(" ", 1)[0]) or k.split(" ", 1)[0].startswith(f)))
                                                       or (len(w) != len(k.split()) and w[0] == k.split()[0] and w[-1] == k.split()[-1]))]
        return hit[0] if len(hit) == 1 else None
