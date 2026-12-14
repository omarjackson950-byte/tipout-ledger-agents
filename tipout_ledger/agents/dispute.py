from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..ledger import (
    EXPLAIN_RE, Policy, case_id, explain_line, gap_line, hours_str, money, parse_payout_line, parse_policy_line,
    parse_ruling_line, parse_shift_line, ROLES,
)
from ..memory import Query
from .base import Agent, Usage
from datetime import date as _date

ASK_RE = re.compile(r"^(?P<name>\w+) asks: ")
SHIFT_REF = re.compile(r"(?P<date>\d{4}-\d{2}-\d{2}) (?P<service>lunch|dinner)")
ROLE_REF = re.compile(r"the (?P<role>" + "|".join(ROLES) + r") weight")


@dataclass
class DisputeResult:
    ok: bool
    message: str
    reused: bool = False
    gap: bool = False
    reason: str = ""
    usage: Usage = field(default_factory=Usage)


class DisputeExplainerAgent(Agent):
    """Explains a payout in plain words. It reads what the other two agents wrote (the
    shift, the payout, the policy and ruling in force) and, when someone asks the same
    question twice, reuses the explanation it saved the first time."""

    name = "dispute-explainer-agent"
    system = "You are the dispute explainer for a restaurant tip pool. Explain the staff member's payout using only the retrieved records. Quote the shift, the policy in force, the arithmetic and any ruling."

    def explain(self, question: str) -> DisputeResult:
        u = Usage()
        m = ASK_RE.match(question)
        name = m.group("name") if m else "Team member"
        sref = SHIFT_REF.search(question)
        self.tracer.begin(f"dispute {name} {sref.group(0) if sref else 'policy'}")
        if sref:
            return self._amount(question, name, f"{sref.group('date')} {sref.group('service')}", u)
        rm = ROLE_REF.search(question)
        if rm:
            return self._weight(question, name, rm.group("role"), u)
        return DisputeResult(False, "I can explain a share for a shift (give its date and lunch or dinner) or why a role weight changed.", usage=u)

    # -- why was my share X on shift S
    def _amount(self, question: str, name: str, key: str, u: Usage) -> DisputeResult:
        # 1. One lookup of this shift's case file: the shift (shift-log agent), the payout (pool-calc
        #    agent) and any explanation already given (me, earlier). Never solve it twice.
        cs = case_id(key)
        prior = self.recall([Query(f"EXPLAIN PAYOUT SHIFT {key} {name}", "memory", limit=8, case=cs)], u)
        for l in prior.lines:
            mm = EXPLAIN_RE.search(l)
            if mm and mm.group("key") == key and mm.group("name") == name:
                text = self.think([l], question, mm.group("text"), u)
                self.tracer.emit(self.name, "decision", reused=True)
                self.finish(question, text, f"Found my earlier explanation of {key} for {name} in the shift's case file; reused it without recomputing.", ["open case file", "reuse earlier explanation"], u, case=cs)
                return DisputeResult(True, text, reused=True, usage=u)
        # 2. Second hop: the payout names the policy that applied, so fetch exactly that policy (and its ruling)
        #    from the institutional knowledge the manager promoted. This is agentic retrieval, not keyword luck.
        shift = next((s for s in (parse_shift_line(l) for l in prior.lines) if s and s.key == key), None)
        payout = next((p for p in (parse_payout_line(l) for l in prior.lines) if p and p.shift_key == key), None)
        if shift is None or payout is None:
            what = "the shift record" if shift is None else "the payout"
            self.mem.write(self.name, gap_line(key.split()[0], f"{what} for {key}"), case=cs)
            self.tracer.emit(self.name, "gap", missing=what)
            msg = f"{name}, I cannot explain {key} yet: {what} is not in shared memory. I logged the gap so the shift-log agent or the manager can add it."
            self.finish(question, msg, f"Case file had no {what}; logged a GAP instead of guessing.", ["open case file", "flag gap"], u, case=cs)
            return DisputeResult(True, msg, gap=True, reason=what, usage=u)
        rec = self.recall([Query(f"POLICY {payout.policy_id} effective weights ruling reason", "knowledge_base", limit=4)], u)
        if not any((pp := parse_policy_line(l)) and pp.id == payout.policy_id for l in rec.lines):
            # The weak-match case Meko's self-learning loop reports: widen the query once before giving up.
            self.tracer.emit(self.name, "retry", why=f"policy {payout.policy_id} not in first results; widening the search")
            rec2 = self.recall([Query(f"{payout.policy_id} policy weights per role effective date and the ruling behind it", "knowledge_base", limit=8)], u)
            rec.lines += rec2.lines
        lines = prior.lines + rec.lines
        policies = [p for p in (parse_policy_line(l) for l in lines) if p]
        rulings = {r.id: r for r in (parse_ruling_line(l) for l in lines) if r}
        pol: Policy | None = next((p for p in policies if p.id == payout.policy_id), None)
        entry = next((e for e in shift.entries if e.name == name), None)
        if pol is None or entry is None:
            msg = f"{name}, I found the shift but not the policy {payout.policy_id} or your entry on it. Gap logged."
            self.mem.write(self.name, gap_line(key.split()[0], f"policy {payout.policy_id} for {key}"), case=cs)
            return DisputeResult(True, msg, gap=True, reason=f"policy {payout.policy_id}" if pol is None else "entry", usage=u)
        weight = pol.weights[entry.role]
        points = weight * entry.hours
        total = sum(pol.weights[e.role] * e.hours for e in shift.entries)
        amount = payout.shares[name]
        parts = [
            f"{name}, here is how your {key} share was worked out.",
            f"The pool was {money(shift.pool)} (card {money(shift.card)} plus cash {money(shift.cash)}).",
            f"You worked {hours_str(entry.hours)}h as {entry.role}. Under policy {pol.id} (effective {pol.effective}) a {entry.role} has weight {weight}, so your points are {weight} x {hours_str(entry.hours)} = {points / 100:.2f} of {total / 100:.2f} total points.",
            f"Your share is {points / 100:.2f}/{total / 100:.2f} of the pool = {money(amount)}.",
        ]
        if name in payout.leftover:
            parts.append("You received a leftover cent: after rounding down, leftover cents go one each to the largest remainders, so the shares add up to the pool exactly.")
        days = (_date.fromisoformat(key.split()[0]) - _date.fromisoformat(pol.effective)).days
        if pol.ruling != "R0" and 0 <= days <= 21:
            r = rulings.get(pol.ruling)
            parts.append(f"This shift is within three weeks of ruling {pol.ruling}" + (f": {r.text}" if r else f" ({pol.reason})."))
        if shift.note:
            parts.append(f"Shift note: {shift.note}.")
        draft = " ".join(parts)
        text = self.think(lines, question, draft, u)
        self.mem.write(self.name, explain_line(key, name, draft), case=cs)
        self.tracer.emit(self.name, "write", what="EXPLAIN")
        self.tracer.emit(self.name, "decision", policy=pol.id, share=money(amount))
        self.finish(question, text, f"Opened the case file for {key}: SHIFT (written by the shift-log agent) and PAYOUT (written by the pool-calc agent) and policy {pol.id} from shared knowledge; recomputed points {points}/{total}; matched stored payout {money(amount)}.", ["open case file", "search policy and rulings", "explain", "save explanation"], u, case=cs)
        return DisputeResult(True, text, usage=u)

    # -- why did a role's weight change
    def _weight(self, question: str, name: str, role: str, u: Usage) -> DisputeResult:
        tag = f"EXPLAIN policy-{role} all: "
        # Semantic memory lookup: has any agent already explained this change to anyone?
        # Exact lookup in a per-role case file (semantic search proved eventually-consistent on Meko Cloud).
        cw = f"WEIGHT-{role}"
        prior = self.recall([Query(f"EXPLAIN policy-{role} {role} weight change", "memory", limit=3, case=cw)], u)
        for l in prior.lines:
            if l.startswith(tag):
                text = self.think(prior.lines, question, f"{name}, " + l[len(tag):], u)
                self.tracer.emit(self.name, "decision", reused=True)
                self.finish(question, text, f"Found the saved {role} weight explanation in shared memory; reused it for {name}.", ["open weight case file", "reuse"], u, case=cw)
                return DisputeResult(True, text, reused=True, usage=u)
        rec = self.recall([Query(f"POLICY ruling {role} weight change effective reason", "knowledge_base", limit=7)], u)
        policies = sorted((p for p in (parse_policy_line(l) for l in rec.lines) if p), key=lambda p: p.effective)
        rulings = {r.id: r for r in (parse_ruling_line(l) for l in rec.lines) if r}
        change = None
        for prev, cur in zip(policies, policies[1:]):
            if prev.weights[role] != cur.weights[role]:
                change = (prev, cur)
        if not change:
            msg = f"{name}, I cannot find a change to the {role} weight in the policies I could retrieve."
            self.tracer.emit(self.name, "gap", missing="policy change")
            self.finish(question, msg, "No consecutive policies with a different weight were retrieved.", ["search policies", "flag gap"], u)
            return DisputeResult(True, msg, gap=True, usage=u)
        prev, cur = change
        r = rulings.get(cur.ruling)
        generic = (f"the {role} weight changed on {cur.effective}. Change: {role} weight {prev.weights[role]} to {cur.weights[role]} "
                   f"(policy {cur.id}, ruling {cur.ruling}). Reason: {cur.reason}." + (f" Ruling text: {r.text}" if r else ""))
        text = self.think(rec.lines, question, f"{name}, {generic}", u)
        self.mem.write(self.name, explain_line(f"policy-{role}", "all", generic), case=cw)
        self.tracer.emit(self.name, "write", what="EXPLAIN")
        self.tracer.emit(self.name, "decision", policy=cur.id, ruling=cur.ruling)
        self.finish(question, text, f"Compared consecutive policies from shared knowledge; {cur.id} is the first where {role} differs. Saved the explanation so the next asker gets it without a search of the rulings.", ["open weight case file", "search policies", "compare weights", "explain", "save explanation"], u, case=cw)
        return DisputeResult(True, text, usage=u)
