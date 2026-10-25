"""Self-check for fetch_job_page's JS-shell guard -- no network calls, just
patches _get_text to return canned HTML."""

from unittest.mock import patch

from src.scraper.url_client import fetch_job_page


def test_rejects_near_empty_page():
    with patch("src.scraper.url_client._get_text", return_value="<html><body><div id='app'></div></body></html>"):
        try:
            fetch_job_page("https://example.wd1.myworkdayjobs.com/job/123")
        except ValueError as e:
            assert "JavaScript" in str(e)
        else:
            raise AssertionError("expected ValueError for near-empty page")


def test_accepts_real_jd():
    html = "<html><body><p>" + "We are looking for a software engineer. " * 20 + "</p></body></html>"
    with patch("src.scraper.url_client._get_text", return_value=html):
        text = fetch_job_page("https://example.com/job/123")
    assert "software engineer" in text


def test_falls_back_to_meta_description():
    jd = "We need a backend engineer. " * 20
    page = f'<html><head><meta name="description" content="{jd}"></head><body><div id="app"></div></body></html>'
    with patch("src.scraper.url_client._get_text", return_value=page):
        text = fetch_job_page("https://jobs.ashbyhq.com/Acme/123")
    assert "backend engineer" in text


if __name__ == "__main__":
    test_rejects_near_empty_page()
    test_accepts_real_jd()
    test_falls_back_to_meta_description()
    print("OK")
