from __future__ import annotations

from ..ledger import Shift, case_id, parse_raw_note, parse_staff_line, shift_line
from ..memory import Query
from .base import Agent, Usage
from dataclasses import dataclass, field


@dataclass
class IngestResult:
    ok: bool
    message: str
    shift: Shift | None = None
    line: str = ""
    flags: list[str] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)


class ShiftLogAgent(Agent):
    """Turns a manager's messy close-out note into one canonical SHIFT line.

    Shared-memory use: it READS the staff roster other agents rely on (to flag a person
    working a different role than usual) and WRITES the shift record that the pool
    calculator and the dispute explainer will later read. It never calls them.
    """

    name = "shift-log-agent"
    system = "You are the shift-log agent for a restaurant. Normalize the close-out note into one SHIFT line and flag anyone who worked a role other than their usual one."

    def ingest(self, raw: str) -> IngestResult:
        u = Usage()
        try:
            shift = parse_raw_note(raw)
        except ValueError as e:
            return IngestResult(False, str(e), usage=u)
        self.tracer.begin(f"ingest {shift.key}")
        names = sorted({e.name for e in shift.entries})
        rec = self.recall([Query("STAFF usual role " + " ".join(names), "memory", limit=20)], u)
        usual = {}
        for line in rec.lines:
            p = parse_staff_line(line)
            if p:
                usual[p[0]] = p[1]
        flags = []
        for e in shift.entries:
            if e.name in usual and usual[e.name] != e.role:
                flags.append(f"role-mismatch {e.name} (usually {usual[e.name]}, worked {e.role})")
        shift.flags = flags
        line = shift_line(shift)
        text = self.think(rec.lines, f"Log this close-out note: {raw}", line, u)
        # The structured line is what gets stored; the model text is only the human-readable receipt.
        self.mem.write(self.name, line, case=case_id(shift.key))
        self.tracer.emit(self.name, "write", what="SHIFT", line=line)
        reasoning = f"Parsed note; looked up usual roles for {len(usual)}/{len(names)} people; flags: {flags or 'none'}."
        self.finish(raw, line, reasoning, ["parse note", "search roster", "flag role changes", "write SHIFT"], u, case=case_id(shift.key))
        return IngestResult(True, text, shift, line, flags, u)
