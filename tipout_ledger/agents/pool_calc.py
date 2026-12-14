from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field

from ..ledger import (
    Payout, Policy, case_id, compute_payout, gap_line, hours_str, money, parse_policy_line, parse_shift_line,
    payout_line, policy_in_force,
)
from ..memory import Query
from .base import Agent, Usage


@dataclass
class CalcResult:
    ok: bool
    message: str
    payout: Payout | None = None
    policy_id: str = ""
    line: str = ""
    sheet_hash: str = ""
    usage: Usage = field(default_factory=Usage)


class PoolCalcAgent(Agent):
    """Splits a shift's pool. Input is only (date, service): the shift record comes from
    shared memory, written earlier by the shift-log agent. The split itself is exact integer
    math (ported from TipOut); no language model ever does arithmetic."""

    name = "pool-calc-agent"
    system = "You are the tip-pool calculator for a restaurant. Use the shift record and the policy in force on that date. Report the split exactly."

    def calc(self, date: str, service: str) -> CalcResult:
        u = Usage()
        key = f"{date} {service}"
        self.tracer.begin(f"calc {key}")
        rec = self.recall([
            Query(f"SHIFT {key} card cash pool crew hours", "memory", limit=4, case=case_id(key)),
            Query("POLICY effective weights ruling reason", "knowledge_base", limit=5),
        ], u)
        shift = next((s for s in (parse_shift_line(l) for l in rec.lines) if s and s.key == key), None)
        policies: list[Policy] = [p for p in (parse_policy_line(l) for l in rec.lines) if p]
        policy = policy_in_force(policies, date)
        if shift is None or policy is None:
            what = "the shift record" if shift is None else "a policy in force"
            self.mem.write(self.name, gap_line(date, what + f" for {key}"), case=case_id(key))
            self.tracer.emit(self.name, "gap", missing=what)
            msg = f"Cannot split {key}: no {what} found in shared memory yet."
            self.finish(f"calc {key}", msg, f"Search came back without {what}.", ["open case file", "search policy", "flag gap"], u, case=case_id(key))
            return CalcResult(False, msg, usage=u)
        payout, points, shares = compute_payout(shift, policy)
        sheet = io.StringIO()
        cw = csv.writer(sheet)
        cw.writerow(["name", "role", "hours", "weight", "points", "share_cents"])
        for e, p, s in zip(shift.entries, points, shares):
            cw.writerow([e.name, e.role, hours_str(e.hours), policy.weights[e.role], p, s])
        h = self.mem.put_artifact(self.name, f"payout-{date}-{service}.csv", sheet.getvalue().encode(), "text/csv")
        line = payout_line(payout) + (f" | sheet #{h[:10]}" if h else "")
        text = self.think(rec.lines, f"Split the pool for {key}", line, u)
        self.mem.write(self.name, line, case=case_id(key))
        self.tracer.emit(self.name, "write", what="PAYOUT", line=line)
        self.tracer.emit(self.name, "decision", policy=policy.id, effective=policy.effective, pool=money(payout.pool))
        reasoning = f"Opened case file {key} and found SHIFT; policies seen: {[p.id for p in policies]}; used {policy.id} (latest effective on or before {date}); split {money(payout.pool)} by weight x hours with largest-remainder rounding."
        self.finish(f"calc {key}", line, reasoning, ["open case file", "search policy", "pick policy by date", "split", "store artifact", "write PAYOUT"], u, case=case_id(key))
        return CalcResult(True, text, payout, policy.id, line, h, u)
