from tipout_ledger.ledger import (
    Policy, compute_payout, case_id, parse_payout_line, parse_policy_line, parse_raw_note, parse_ruling_line,
    parse_shift_line, parse_staff_line, payout_line, policy_in_force, policy_line, shift_line, money, parse_money,
)
from tipout_ledger.synth import build_world, history_lines, raw_note


def test_money_roundtrip():
    for c in (0, 5, 100, 41233, 123456789):
        assert parse_money(money(c)) == c


def test_note_and_line_roundtrip():
    w = build_world(7, 40)
    for s in w.shifts:
        assert parse_raw_note(raw_note(s)).entries == s.entries
        assert parse_shift_line(shift_line(s)) == s


def test_history_lines_parse():
    w = build_world(7, 40)
    h = history_lines(w)
    assert len(h["SHIFT"]) == len(h["PAYOUT"]) == 40
    for line in h["PAYOUT"]:
        p = parse_payout_line(line)
        assert p and sum(p.shares.values()) == p.pool
    assert [parse_policy_line(l).id for l in h["POLICY"]] == ["P1", "P2", "P3"]
    assert parse_ruling_line(h["RULING"][1]).id == "R1"
    assert parse_staff_line(h["STAFF"][0])


def test_policy_in_force_by_date():
    w = build_world(7, 120)
    p2 = w.policies[1]
    assert policy_in_force(w.policies, p2.effective).id == "P2"
    assert policy_in_force(w.policies, "2026-01-05").id == "P1"
    assert policy_in_force(w.policies, "2026-12-31").id == "P3"
    assert policy_in_force(w.policies, "2025-01-01") is None


def test_payout_conserves_pool_and_marks_leftover():
    w = build_world(7, 60)
    for s in w.shifts:
        pay, points, shares = compute_payout(s, w.policy_for(s.date))
        assert sum(shares) == s.pool
        assert sum(pay.shares.values()) == s.pool


def test_case_id():
    assert case_id("2026-03-06 dinner") == "S20260306D"
