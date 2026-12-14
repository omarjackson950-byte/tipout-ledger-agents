import json
import os

import pytest

from tipout_ledger.tipmath import split_pool

FIX = os.path.join(os.path.dirname(__file__), "..", "fixtures", "splits.json")


def test_shared_tipout_vectors():
    cases = json.load(open(FIX))["cases"]
    assert len(cases) >= 10
    for c in cases:
        assert split_pool(c["pool"], c["points"]) == c["shares"], c["name"]


def test_conserves_and_rejects():
    assert sum(split_pool(41233, [600, 700, 125, 999])) == 41233
    with pytest.raises(ValueError):
        split_pool(5, [0, 0])
    with pytest.raises(ValueError):
        split_pool(-1, [1])
