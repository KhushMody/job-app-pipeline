from src.fit_gate.calibrate import compare


def _rows():
    return [
        {"slug": "a", "label": "keep", "score": 4},
        {"slug": "b", "label": "keep", "score": 2},  # good job the gate would drop
        {"slug": "c", "label": "skip", "score": 1},
        {"slug": "d", "label": "skip", "score": 3},  # bad job the gate would keep (cheap mistake)
    ]


def test_compare_splits_the_two_error_types():
    wrongly_skipped, wrongly_kept = compare(_rows())
    assert [r["slug"] for r in wrongly_skipped] == ["b"]
    assert [r["slug"] for r in wrongly_kept] == ["d"]


def test_compare_boundary_score_three_is_kept():
    wrongly_skipped, _ = compare([{"slug": "x", "label": "keep", "score": 3}])
    assert wrongly_skipped == []
