"""Canonical ledger line formats shared by every agent, plus their parsers.

Agents write short, self-describing lines like:

  SHIFT 2026-02-12 dinner | card $350.00 cash $62.50 pool $412.50 | Ana busser 5.50h; ...
  PAYOUT 2026-02-12 dinner policy P2 | pool $412.50 | Ana $63.46; ...
  POLICY P2 effective 2026-02-10: weights server 10 ... | ruling R1 | reason: ...

Canonical lines keep retrieval honest (an exact date, name or id finds the line) and
keep token counts small. Every line in this repository's demo data is SYNTHETIC.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from .tipmath import floor_shares, split_pool

ROLES = ["server", "bartender", "busser", "barback", "host"]
ROLE_CODES = {"S": "server", "BAR": "bartender", "BUS": "busser", "BB": "barback", "H": "host"}
CODE_OF = {v: k for k, v in ROLE_CODES.items()}


def money(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}${cents // 100}.{cents % 100:02d}"


def parse_money(s: str) -> int:
    s = s.strip().lstrip("$").replace(",", "")
    whole, _, frac = s.partition(".")
    return int(whole or 0) * 100 + int((frac + "00")[:2])


def hours_str(h: int) -> str:
    return f"{h // 100}.{h % 100:02d}"


def parse_hours(s: str) -> int:
    whole, _, frac = s.strip().rstrip("h").partition(".")
    return int(whole or 0) * 100 + int((frac + "00")[:2])


@dataclass(frozen=True)
class Entry:
    name: str
    role: str
    hours: int  # hundredths of an hour


@dataclass
class Shift:
    date: str
    service: str  # lunch | dinner
    card: int  # cents
    cash: int  # cents
    entries: list[Entry]
    note: str = ""
    flags: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.date} {self.service}"

    @property
    def pool(self) -> int:
        return self.card + self.cash


@dataclass
class Policy:
    id: str
    effective: str
    weights: dict[str, int]
    reason: str
    ruling: str


@dataclass
class Ruling:
    id: str
    date: str
    text: str


# ---------------------------------------------------------------- raw notes
RAW_RE = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2}) (?P<service>lunch|dinner) \| card (?P<card>\$[\d,.]+) \| cash (?P<cash>\$[\d,.]+) \| (?P<crew>[^|]+?)(?: \| note: (?P<note>.*))?$"
)


def format_raw_note(s: Shift) -> str:
    crew = ", ".join(f"{e.name} {CODE_OF[e.role]} {hours_str(e.hours)}" for e in s.entries)
    out = f"{s.date} {s.service} | card {money(s.card)} | cash {money(s.cash)} | {crew}"
    return out + (f" | note: {s.note}" if s.note else "")


def parse_raw_note(raw: str) -> Shift:
    m = RAW_RE.match(raw.strip())
    if not m:
        raise ValueError("Could not read that shift note. Expected: DATE lunch|dinner | card $X | cash $Y | Name CODE hours, ... | note: ...")
    entries = []
    for part in m.group("crew").split(","):
        bits = part.split()
        if len(bits) != 3 or bits[1] not in ROLE_CODES:
            raise ValueError(f"Bad crew entry: {part.strip()!r} (roles: {', '.join(ROLE_CODES)})")
        entries.append(Entry(bits[0], ROLE_CODES[bits[1]], parse_hours(bits[2])))
    return Shift(m.group("date"), m.group("service"), parse_money(m.group("card")), parse_money(m.group("cash")), entries, (m.group("note") or "").strip())


# ---------------------------------------------------------------- ledger lines
def shift_line(s: Shift) -> str:
    crew = "; ".join(f"{e.name} {e.role} {hours_str(e.hours)}h" for e in s.entries)
    line = f"SHIFT {s.key} | card {money(s.card)} cash {money(s.cash)} pool {money(s.pool)} | {crew}"
    if s.note:
        line += f" | note: {s.note}"
    if s.flags:
        line += f" | flags: {'; '.join(s.flags)}"
    return line


SHIFT_RE = re.compile(
    r"^SHIFT (?P<date>\d{4}-\d{2}-\d{2}) (?P<service>lunch|dinner) \| card (?P<card>\$[\d.]+) cash (?P<cash>\$[\d.]+) pool \$[\d.]+ \| (?P<crew>[^|]+?)(?: \| note: (?P<note>[^|]*?))?(?: \| flags: (?P<flags>.*))?$"
)


def parse_shift_line(line: str) -> Optional[Shift]:
    m = SHIFT_RE.match(line.strip())
    if not m:
        return None
    entries = []
    for part in m.group("crew").split(";"):
        bits = part.split()
        if len(bits) != 3:
            return None
        entries.append(Entry(bits[0], bits[1], parse_hours(bits[2])))
    flags = [f.strip() for f in (m.group("flags") or "").split(";") if f.strip()]
    return Shift(m.group("date"), m.group("service"), parse_money(m.group("card")), parse_money(m.group("cash")), entries, (m.group("note") or "").strip(), flags)


def weights_str(w: dict[str, int]) -> str:
    return " ".join(f"{r} {w[r]}" for r in ROLES)


def policy_line(p: Policy) -> str:
    return f"POLICY {p.id} effective {p.effective}: weights {weights_str(p.weights)} | ruling {p.ruling} | reason: {p.reason}"


POLICY_RE = re.compile(r"POLICY (?P<id>P\d+) effective (?P<eff>\d{4}-\d{2}-\d{2}): weights (?P<w>(?:[a-z]+ \d+ ?)+)\| ruling (?P<ruling>R\d+) \| reason: (?P<reason>.*)")


def parse_policy_line(text: str) -> Optional[Policy]:
    m = POLICY_RE.search(text)
    if not m:
        return None
    toks = m.group("w").split()
    weights = {toks[i]: int(toks[i + 1]) for i in range(0, len(toks), 2)}
    return Policy(m.group("id"), m.group("eff"), weights, m.group("reason").strip(), m.group("ruling"))


def ruling_line(r: Ruling) -> str:
    return f"RULING {r.id} {r.date}: {r.text}"


RULING_RE = re.compile(r"RULING (?P<id>R\d+) (?P<date>\d{4}-\d{2}-\d{2}): (?P<text>.*)")


def parse_ruling_line(text: str) -> Optional[Ruling]:
    m = RULING_RE.search(text)
    return Ruling(m.group("id"), m.group("date"), m.group("text").strip()) if m else None


def staff_line(name: str, role: str, since: str) -> str:
    return f"STAFF {name}: usual role {role}; on the roster since {since}"


STAFF_RE = re.compile(r"STAFF (?P<name>\w+): usual role (?P<role>[a-z]+);")


def parse_staff_line(text: str) -> Optional[tuple[str, str]]:
    m = STAFF_RE.search(text)
    return (m.group("name"), m.group("role")) if m else None


@dataclass
class Payout:
    shift_key: str
    policy_id: str
    pool: int
    shares: dict[str, int]
    leftover: list[str]  # names that got a leftover cent


def compute_payout(shift: Shift, policy: Policy) -> tuple[Payout, list[int], list[int]]:
    points = [policy.weights[e.role] * e.hours for e in shift.entries]
    shares = split_pool(shift.pool, points)
    floors = floor_shares(shift.pool, points)
    leftover = [e.name for e, s, f in zip(shift.entries, shares, floors) if s > f]
    by_name: dict[str, int] = {}
    for e, s in zip(shift.entries, shares):
        by_name[e.name] = by_name.get(e.name, 0) + s
    return Payout(shift.key, policy.id, shift.pool, by_name, leftover), points, shares


def payout_line(p: Payout) -> str:
    who = "; ".join(f"{n} {money(c)}" for n, c in p.shares.items())
    left = ", ".join(p.leftover) if p.leftover else "none"
    return f"PAYOUT {p.shift_key} policy {p.policy_id} | pool {money(p.pool)} | {who} | leftover cent to: {left}"


PAYOUT_RE = re.compile(r"PAYOUT (?P<date>\d{4}-\d{2}-\d{2}) (?P<service>lunch|dinner) policy (?P<pid>P\d+) \| pool (?P<pool>\$[\d.]+) \| (?P<who>.+?) \| leftover cent to: (?P<left>[^|]*?)(?: \| sheet #(?P<sheet>\w+))?$")


def parse_payout_line(text: str) -> Optional[Payout]:
    m = PAYOUT_RE.search(text)
    if not m:
        return None
    shares = {}
    for part in m.group("who").split(";"):
        n, _, amt = part.strip().partition(" ")
        shares[n] = parse_money(amt)
    left = [] if m.group("left").strip() == "none" else [x.strip() for x in m.group("left").split(",")]
    return Payout(f"{m.group('date')} {m.group('service')}", m.group("pid"), parse_money(m.group("pool")), shares, left)


def explain_line(shift_key: str, name: str, text: str) -> str:
    return f"EXPLAIN {shift_key} {name}: {text}"


EXPLAIN_RE = re.compile(r"EXPLAIN (?P<key>\d{4}-\d{2}-\d{2} (?:lunch|dinner)) (?P<name>\w+): (?P<text>.*)", re.S)


def gap_line(date: str, what: str) -> str:
    return f"GAP {date}: no record found for {what}; waiting for the shift log to ingest it"


def case_id(shift_key: str) -> str:
    """Stable id of a shift's case file, e.g. 2026-03-06 dinner -> S20260306D."""
    d, s = shift_key.split()
    return "S" + d.replace("-", "") + s[0].upper()


ROSTER_CASE = "ROSTER"


def policy_in_force(policies: list[Policy], date: str) -> Optional[Policy]:
    eligible = [p for p in policies if p.effective <= date]
    return max(eligible, key=lambda p: p.effective) if eligible else None
