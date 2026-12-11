"""The noise band of the scorecard: a small fall of a structure metric that few documents make is named as such, and
does not fail the run only when it is asked for (`--noise-band`)."""

from evals.run import BAND_FALL, METRICS, compare, noise_band


def _card(values: dict[str, float], metric: str = "mhs") -> dict:
    documents = {name: {m: (value if m == metric else 1.0) for m in METRICS} for name, value in values.items()}
    means = {}
    for m in METRICS:
        column = [scores[m] for scores in documents.values()]
        means[m] = {"mean": round(sum(column) / len(column), 4), "documents": len(column)}
    return {"means": means, "documents": documents}


def _sixty(**changed: float) -> dict[str, float]:
    values = {f"d{index:02}": 0.9 for index in range(60)}
    values.update(changed)
    return values


def test_one_document_that_falls_a_little_is_inside_the_band() -> None:
    inside, why = noise_band(_card(_sixty(d07=0.6)), _card(_sixty()), "mhs")
    assert inside
    assert "1 of 60 documents fell (d07)" in why


def test_a_fall_that_many_documents_share_is_outside_however_small() -> None:
    lowered = {f"d{index:02}": 0.89 for index in range(12)}
    inside, why = noise_band(_card(_sixty(**lowered)), _card(_sixty()), "mhs")
    assert not inside
    assert "12 documents fell, more than 2" in why
    assert "the interval lies below zero" in why


def test_a_fall_larger_than_the_band_is_outside_even_when_one_document_makes_it() -> None:
    fall = BAND_FALL * 60 + 0.05  # one document alone takes the mean down by more than the band
    inside, why = noise_band(_card(_sixty(d03=0.9 - fall)), _card(_sixty()), "mhs")
    assert not inside
    assert "the mean fell by" in why


def test_text_metrics_and_paragraphs_have_no_band() -> None:
    for metric in ("words", "nid", "paras"):
        inside, why = noise_band(_card(_sixty(d07=0.6), metric), _card(_sixty(), metric), metric)
        assert not inside
        assert "has no band" in why


def test_the_interval_is_the_same_on_every_run() -> None:
    lowered = {"d01": 0.5, "d02": 0.7}
    first = noise_band(_card(_sixty(**lowered)), _card(_sixty()), "mhs")
    assert all(noise_band(_card(_sixty(**lowered)), _card(_sixty()), "mhs") == first for _ in range(3))


def test_a_fall_inside_the_band_fails_the_run_unless_the_band_is_asked_for() -> None:
    now, before = _card(_sixty(d07=0.6)), _card(_sixty())
    lines, fell = compare(now, before, 0.002)
    assert fell
    assert any("FELL (inside the noise band; --noise-band not given)" in line for line in lines)
    lines, fell = compare(now, before, 0.002, band=True)
    assert not fell
    assert any("fell (inside the noise band)" in line for line in lines)


def test_the_band_lets_no_fall_outside_it_pass() -> None:
    lowered = {f"d{index:02}": 0.85 for index in range(10)}
    lines, fell = compare(_card(_sixty(**lowered)), _card(_sixty()), 0.002, band=True)
    assert fell
    assert any("mhs outside the noise band" in line for line in lines)


def test_a_value_that_is_gone_is_a_fall() -> None:
    # tables past the size the metric reads, no paragraph of the reference left: the value of the run is None
    now = _card(_sixty())
    for name in ("d01", "d02", "d03"):
        now["documents"][name]["mhs"] = None
    inside, why = noise_band(now, _card(_sixty()), "mhs")
    assert not inside
    assert "3 documents fell" in why


def test_a_wrecked_document_is_outside_however_many_documents_there_are() -> None:
    values = {f"d{index:03}": 0.9 for index in range(300)}
    inside, why = noise_band(_card({**values, "d005": 0.0}), _card(values), "mhs")
    assert not inside
    assert "a document fell by 0.9000" in why


def test_a_document_that_fell_and_lost_text_is_outside() -> None:
    now = _card(_sixty(d07=0.7))
    now["documents"]["d07"]["words"] = 0.95
    inside, why = noise_band(now, _card(_sixty()), "mhs")
    assert not inside
    assert "lost text" in why


def test_the_fall_compare_measured_is_held_to_the_band_too() -> None:
    inside, why = noise_band(_card(_sixty(d07=0.6)), _card(_sixty()), "mhs", fall=-0.02)
    assert not inside
    assert "the mean fell by 0.0200" in why


def test_a_document_whose_value_is_gone_is_named_even_when_the_mean_does_not_fall() -> None:
    values = {f"d{index:03}": 0.9 for index in range(200)}
    before = _card({**values, "d007": 0.4}, "teds")
    now = _card(values, "teds")
    now["documents"]["d007"]["teds"] = None  # the mean of the others is higher than with it: it rises
    lines, fell = compare(now, before, 0.002)
    assert not fell
    assert "documents with a value in the baseline and none now: 1 (d007 teds)" in lines
