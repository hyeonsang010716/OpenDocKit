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


def test_a_text_metric_has_no_band() -> None:
    inside, why = noise_band(_card(_sixty(d07=0.6), "words"), _card(_sixty(), "words"), "words")
    assert not inside
    assert "text metric" in why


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


def test_paragraphs_are_weighed_as_their_mean_is() -> None:
    before, now = _card(_sixty(), "paras"), _card(_sixty(d05=0.5), "paras")
    for card in (before, now):
        for name, scores in card["documents"].items():
            scores["paras_held"] = 200 if name == "d05" else 1
    inside, why = noise_band(now, before, "paras")
    # d05 holds most of the paragraphs: its fall is most of the mean's, more than the band allows
    assert not inside
    assert "the mean fell by" in why
