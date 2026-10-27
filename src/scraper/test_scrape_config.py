import re

import pytest

from src.config import DEFAULTS
from src.scraper import scrape

# Migration check pinning the original behavior.
# Oracle: the original hardcoded regexes from main:src/scraper/scrape.py
OLD_TITLE = re.compile(
    r"\b(software engineer|swe|backend engineer|back-end engineer|"
    r"ai engineer|ml engineer|machine learning engineer|applied scientist)\b",
    re.IGNORECASE,
)
OLD_SENIOR = re.compile(
    r"\b(senior|sr\.?|staff|principal|lead|manager|director|architect)\b",
    re.IGNORECASE,
)
OLD_INTERN = re.compile(r"\b(intern|internship|co-?op)\b", re.IGNORECASE)
OLD_CLEARANCE = re.compile(
    r"must be (?:a |an )?(?:u\.?s\.?|united states) citizen"
    r"|applicants?[^.]{0,40}must be[^.]{0,20}citizens?"
    r"|clearance level:?\s*(?:ts/sci|top secret|secret|confidential|public trust)",
    re.IGNORECASE,
)

TITLES = [
    "Software Engineer", "Sr. Software Engineer", "Senior Software Engineer",
    "SWE Intern", "Software Engineer (Co-op)", "Software Engineer Coop",
    "Software Engineer Internship", "Staff ML Engineer", "Principal Architect",
    "Applied Scientist", "Backend Engineer", "Back-End Engineer",
    "Lead AI Engineer", "Engineering Manager", "Director, Software Engineer",
    "Machine Learning Engineer II", "Data Analyst", "Product Manager",
    "Software Engineer, Sr", "Sr Backend Engineer", "Cooperative Software Engineer",
    "International Software Engineer", "Leadership Software Engineer",
    "Software Engineer - New Grad", "ai engineer",
]
LOCATIONS = ["London, UK", "London, UK, Chicago, IL", "San Francisco", "Remote",
             "New York, NY", "Toronto, Canada", "", "Bangalore, India, USA"]
TEXTS = [
    "You must be a U.S. citizen to apply.",
    "Applicants must be US citizens.",
    "Clearance level: TS/SCI",
    "clearance level: public trust required",
    "We do not discriminate on race, color, citizenship, marital status.",
    "Clearance eligibility may be required depending on program.",
    "5 years of professional experience required.",
    "2 years of experience preferred.",
    "2-12+ years of industry experience",
    "New grad candidates: do not apply, see our other req.",
    "Great team, build things.",
]


def _job(title="Software Engineer", location="Remote", text="Build things."):
    return {"title": title, "location": location, "raw_text": text}


def _old_us(loc):
    if scrape.US_STATE_RE.search(loc) or scrape.US_PHRASE_RE.search(loc):
        return True
    return not scrape.NON_US_LOCATION_RE.search(loc)


def _old_relevant(job):
    title, text = job["title"], job["raw_text"]
    if not OLD_TITLE.search(title) or OLD_SENIOR.search(title) or OLD_INTERN.search(title):
        return False
    if not _old_us(job.get("location", "")):
        return False
    if OLD_CLEARANCE.search(text) or scrape.NEW_GRAD_EXCLUDED_RE.search(text):
        return False
    years = [int(m.group(1)) for m in scrape.MIN_YEARS_RE.finditer(text)]
    return not years or min(years) <= 3


@pytest.mark.parametrize("title", TITLES)
def test_default_titles_match_original(title):
    assert scrape.is_relevant(_job(title)) == _old_relevant(_job(title))


@pytest.mark.parametrize("loc", LOCATIONS)
def test_default_locations_match_original(loc):
    assert scrape.is_us_location(loc) == _old_us(loc)
    assert scrape.is_relevant(_job(location=loc)) == _old_relevant(_job(location=loc))


@pytest.mark.parametrize("text", TEXTS)
def test_default_texts_match_original(text):
    assert scrape.is_relevant(_job(text=text)) == _old_relevant(_job(text=text))


def test_known_outcomes():
    assert not scrape.is_relevant(_job("Sr. Software Engineer"))
    assert not scrape.is_relevant(_job("Software Engineer Coop"))
    assert scrape.is_relevant(_job("Applied Scientist"))
    assert not scrape.is_relevant(_job(text="You must be a U.S. citizen"))
    assert scrape.is_relevant(_job(text="EEO: race, color, citizenship, marital status"))
    assert not scrape.is_relevant(_job(text="5 years of professional experience"))
    assert scrape.is_relevant(_job(text="2 years of experience"))
    assert not scrape.is_relevant(_job(location="London, UK"))
    assert scrape.is_relevant(_job(location="London, UK, Chicago, IL"))


def cfg(**kw):
    return {**DEFAULTS, **kw}


@pytest.fixture(autouse=True)
def default_settings(monkeypatch):
    use(monkeypatch)
    monkeypatch.setattr(scrape, "MAX_MIN_YEARS", DEFAULTS["max_years_required"])
    monkeypatch.setattr(scrape, "DAILY_CAP", DEFAULTS["daily_cap"])
    monkeypatch.setattr(scrape, "US_ONLY", DEFAULTS["us_only"])


def use(monkeypatch, **kw):
    title, senior, intern, clearance = scrape._build_filters(cfg(**kw))
    monkeypatch.setattr(scrape, "TITLE_KEYWORDS", title)
    monkeypatch.setattr(scrape, "SENIOR_KEYWORDS", senior)
    monkeypatch.setattr(scrape, "INTERN_KEYWORDS", intern)
    monkeypatch.setattr(scrape, "CLEARANCE_CITIZENSHIP_RE", clearance)


def test_us_only_false(monkeypatch):
    monkeypatch.setattr(scrape, "US_ONLY", False)
    assert scrape.is_us_location("London, UK")
    assert scrape.is_relevant(_job(location="London, UK"))


def test_clearance_removed_from_skip_list(monkeypatch):
    use(monkeypatch, skip_postings_that_require=["citizenship", "phd"])
    assert scrape.is_relevant(_job(text="Clearance level: TS/SCI"))
    assert not scrape.is_relevant(_job(text="Applicants must be US citizens"))


def test_citizenship_removed_from_skip_list(monkeypatch):
    use(monkeypatch, skip_postings_that_require=["clearance"])
    assert scrape.is_relevant(_job(text="You must be a U.S. citizen"))
    assert not scrape.is_relevant(_job(text="Clearance level: TS/SCI"))


def test_neither_rule_skips_check(monkeypatch):
    use(monkeypatch, skip_postings_that_require=["phd"])
    assert scrape.is_relevant(_job(text="You must be a U.S. citizen. Clearance level: TS/SCI"))


def test_custom_role(monkeypatch):
    use(monkeypatch, roles=["data engineer"])
    assert scrape.is_relevant(_job("Data Engineer"))
    assert not scrape.is_relevant(_job("Software Engineer"))


def test_added_exclude_word(monkeypatch):
    use(monkeypatch, exclude_title_words=DEFAULTS["exclude_title_words"] + ["contract"])
    assert not scrape.is_relevant(_job("Contract Software Engineer"))
    assert scrape.is_relevant(_job("Software Engineer"))


def test_empty_exclude_words_reject_nothing(monkeypatch):
    use(monkeypatch, exclude_title_words=[])
    assert scrape.is_relevant(_job("Senior Software Engineer Intern"))


def test_empty_roles_match_nothing(monkeypatch):
    use(monkeypatch, roles=[])
    assert not scrape.is_relevant(_job("Software Engineer"))


def test_custom_max_years(monkeypatch):
    text = "2 years of experience"
    assert scrape.is_relevant(_job(text=text))
    monkeypatch.setattr(scrape, "MAX_MIN_YEARS", 1)
    assert not scrape.is_relevant(_job(text=text))


def test_symbol_role(monkeypatch):
    use(monkeypatch, roles=["c++ engineer", ".net developer"])
    assert scrape.is_relevant(_job("C++ Engineer"))
    assert scrape.is_relevant(_job(".NET Developer"))
    assert not scrape.is_relevant(_job("C Engineer"))


def test_uppercase_duplicate_and_multiword(monkeypatch):
    use(monkeypatch, roles=["Data Engineer", "data engineer", "Platform Software Engineer"],
        exclude_title_words=["LEAD", "lead"])
    assert scrape.is_relevant(_job("data ENGINEER"))
    assert scrape.is_relevant(_job("Platform Software Engineer"))
    assert not scrape.is_relevant(_job("Lead Data Engineer"))
    assert scrape.is_relevant(_job("Data Engineer, Leadership Program"))


@pytest.mark.parametrize("words", [[""], [" ", "  "]])
def test_blank_words_match_nothing(monkeypatch, words):
    use(monkeypatch, exclude_title_words=words)
    assert scrape.is_relevant(_job("Senior Software Engineer Intern"))
    use(monkeypatch, roles=words)
    assert not scrape.is_relevant(_job("Software Engineer"))


def test_blank_entry_among_words_is_ignored(monkeypatch):
    use(monkeypatch, exclude_title_words=["lead", ""])
    assert scrape.is_relevant(_job("Software Engineer"))
    assert not scrape.is_relevant(_job("Lead Software Engineer"))


def test_custom_intern_word_alone(monkeypatch):
    use(monkeypatch, exclude_title_words=["internship"])
    assert not scrape.is_relevant(_job("Software Engineer Internship"))
    assert scrape.is_relevant(_job("Software Engineer Intern"))
    assert scrape.is_relevant(_job("Senior Software Engineer"))
