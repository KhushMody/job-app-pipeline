import pytest

from src.fit_gate import calibrate
from src.fit_gate.calibrate import compare, run, sample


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


def _postings(tmp_path, names):
    raw = tmp_path / "raw"
    raw.mkdir()
    for n in names:
        (raw / f"{n}.txt").write_text(f"Title {n} at Co\nbody\n")
    return raw


def test_sample_refuses_to_overwrite_existing_csv(tmp_path, monkeypatch):
    csv_path = tmp_path / "cal.csv"
    csv_path.write_text("my,labels\n")
    monkeypatch.setattr(calibrate, "CSV_PATH", str(csv_path))
    monkeypatch.setattr(calibrate, "RAW_JD_DIR", str(_postings(tmp_path, ["a"])))
    with pytest.raises(SystemExit):
        sample()
    assert csv_path.read_text() == "my,labels\n"


def test_sample_writes_header_and_rows_on_fresh_path(tmp_path, monkeypatch):
    csv_path = tmp_path / "cal.csv"
    monkeypatch.setattr(calibrate, "CSV_PATH", str(csv_path))
    monkeypatch.setattr(calibrate, "RAW_JD_DIR", str(_postings(tmp_path, ["a", "b", "c"])))
    sample(n=2)
    lines = csv_path.read_text().splitlines()
    assert lines[0] == "slug,title,label"
    assert len(lines) == 3 and all(line.endswith(",") for line in lines[1:])


def test_run_survives_a_single_failure(tmp_path, monkeypatch, capsys):
    csv_path = tmp_path / "cal.csv"
    csv_path.write_text("slug,title,label\na,Title a,keep\nb,Title b,skip\n")
    monkeypatch.setattr(calibrate, "CSV_PATH", str(csv_path))
    monkeypatch.setattr(calibrate, "RAW_JD_DIR", str(_postings(tmp_path, ["a", "b"])))
    calls = []

    def fake_score(text):
        calls.append(text)
        if len(calls) == 1:
            raise RuntimeError("boom")
        return {"score": 4, "reason": "ok"}

    monkeypatch.setattr(calibrate, "score_job", fake_score)
    run()
    out = capsys.readouterr().out
    assert "ERROR  Title a: RuntimeError: boom" in out
    assert "1 labelled" in out and "1 errored" in out
