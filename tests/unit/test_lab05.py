import pytest

from lab05.workloads import PARTICIPANTS, VARIANTS, delay_seconds


@pytest.mark.parametrize("variant,text,delay", [
    (1, "Repair...", 3), (1, "No dots", 0),
    (2, "ABC", 3), (2, "ЯЮ", 2),
    (4, "2", 2), (4, "0.5", 0.5),
])
def test_variant_uses_guide_delay_rule(variant, text, delay):
    assert delay_seconds(variant, text) == delay


@pytest.mark.parametrize("text", ["-1", "nan", "inf", "hello"])
def test_numeric_delay_rejects_invalid_input(text):
    with pytest.raises(ValueError):
        delay_seconds(4, text)


def test_random_delay_uses_inclusive_one_to_five(monkeypatch):
    def choose(low, high):
        assert (low, high) == (1, 5)
        return high
    monkeypatch.setattr("lab05.workloads.random.randint", choose)
    assert delay_seconds(3, "Any message") == 5


def test_durable_variants_and_unique_approved_assignments():
    assert {v for v, (_, durable, _) in VARIANTS.items() if durable} == {2, 4}
    assert {p["variant"] for p in PARTICIPANTS.values()} == {1, 2, 3, 4}
    for participant in PARTICIPANTS.values():
        digit = int(participant["ticket"][-1])
        assert participant["calculated"] == (digit % 4 or 4)
    assert PARTICIPANTS["participant_4"]["variant"] == 1
