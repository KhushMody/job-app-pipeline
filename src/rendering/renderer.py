"""
Rendering
=========
Input:  reviewed/approved bullets (from review.py) + data/bullet_bank.json
        (for role/project metadata: company, dates, title/tags) + data/profile.json
        (header: name, contact, education, skills)
Output: rendered resume docx in data/resumes_generated/<slug>.docx

Formatting comes from cloning paragraphs out of existing_resume/
resume_template.docx -- a proven one-page resume -- rather than
guessing at font sizes/spacing. Each paragraph "shape" (name, contact line,
section heading, skill line, role header, bullet, project header, education
lines) is captured once from that file, then reused with new text for every
generated resume. This also means margins/fonts/spacing all update for every
future resume just by editing that one template file.

Experience/project sections keep bullet_bank.json's original role/project
order (already reverse-chronological) -- a role or project is only included
if it has at least one approved bullet for this JD.

One-page check: render, then check the actual page count by converting to
PDF with LibreOffice (`soffice --headless --convert-to pdf`) and counting
pages with pypdf. If it's over one page, drop the lowest-priority bullet
(reserve tier first, then supporting; projects before experience) and
re-render, looping until it fits or nothing's left to drop -- printing what
got dropped rather than silently shipping a 2-page resume or silently
cutting content the user can't see. Falls back to a character-count estimate
if `soffice` isn't installed, so this still works in environments without
LibreOffice, just less precisely.
"""

import copy
import json
import os
import re
import shutil
import subprocess
import tempfile

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

HERE = os.path.dirname(os.path.abspath(__file__))
BANK_PATH = os.path.join(HERE, "..", "..", "data", "bullet_bank.json")
PROFILE_PATH = os.path.join(HERE, "..", "..", "data", "profile.json")
OUTPUT_DIR = os.path.join(HERE, "..", "..", "data", "resumes_generated")
TEMPLATE_PATH = os.path.join(HERE, "..", "..", "existing_resume", "resume_template.docx")

# Paragraph index of each "shape" in TEMPLATE_PATH -- see module docstring.
PROTO_INDEX = {
    "name": 0, "contact": 1, "section": 2, "skill": 3,
    "role_header": 9, "bullet": 10, "project_header": 25,
    "edu_school": 34, "edu_degree": 35,
}

# Rough capacity budget for the one-page heuristic: content area height (in
# points) divided by an estimated average line height. This is an estimate,
# not a real layout engine -- no PDF renderer is available in this
# environment to measure exactly, so it uses a conservative points-per-line
# figure and a chars-per-line estimate per font size.
PAGE_CONTENT_HEIGHT_PT = 11 * 72 - (0.4 + 0.4) * 72  # letter page minus template's top/bottom margins
PAGE_CONTENT_WIDTH_CHARS_AT_8_5PT = 112  # ~chars/line at 8.5pt Arial across a 7.5in text column


def _load_protos(template_path: str = TEMPLATE_PATH):
    """
    Open the template and deep-copy each named prototype paragraph's XML.
    Asserts the template still has the structural features we rely on, so a
    future edit to the template that removes bullets/tab stops fails loudly
    instead of silently mis-rendering.
    """
    doc = Document(template_path)
    paras = doc.paragraphs
    protos = {key: copy.deepcopy(paras[idx]._p) for key, idx in PROTO_INDEX.items()}

    bullet_numpr = protos["bullet"].find(qn("w:pPr")).find(qn("w:numPr"))
    assert bullet_numpr is not None, (
        f"{template_path} paragraph {PROTO_INDEX['bullet']} is expected to be a bulleted "
        "list item -- template structure changed"
    )
    role_header_text = "".join(t.text or "" for t in protos["role_header"].iter(qn("w:t")))
    assert "\t" in role_header_text, (
        f"{template_path} paragraph {PROTO_INDEX['role_header']} is expected to contain a "
        "tab stop for right-aligned dates -- template structure changed"
    )

    # The template's own right-tab stop lands 0.5in short of the true right
    # margin -- push role/education date tabs out to the actual content-area
    # edge so dates land flush-right instead of stopping short of it.
    section = doc.sections[0]
    content_width_twips = round((section.page_width.inches - section.left_margin.inches - section.right_margin.inches) * 1440)
    for key in ("role_header", "edu_school"):
        tab = protos[key].find(qn("w:pPr")).find(qn("w:tabs")).find(qn("w:tab"))
        tab.set(qn("w:pos"), str(content_width_twips))

    return doc, protos, content_width_twips


def _fill(proto_p, texts: list):
    """
    Clone a prototype paragraph, filling its runs (in order) with new text.
    A "\t" in a text value becomes a real <w:tab/> element, not a literal tab
    character inside <w:t> -- the latter is what the template itself uses
    (tolerated by Word, but silently dropped by some other renderers), so
    writing it that way would just reproduce the same bug in every resume.
    """
    p = copy.deepcopy(proto_p)
    runs = p.findall(qn("w:r"))
    for run, text in zip(runs, texts):
        t = run.find(qn("w:t"))
        if "\t" not in text:
            t.text = text
            t.set(qn("xml:space"), "preserve")
            continue

        before, after = text.split("\t", 1)
        t.text = before
        t.set(qn("xml:space"), "preserve")
        t.addnext(OxmlElement("w:tab"))
        after_t = OxmlElement("w:t")
        after_t.text = after
        after_t.set(qn("xml:space"), "preserve")
        run.append(after_t)
    return p


def _fill_single_run(proto_p, text: str):
    """
    Like _fill, but for paragraphs whose template text may include
    hyperlinks (e.g. the contact line's github/linkedin links) -- hyperlink
    runs live inside <w:hyperlink> wrappers, not as direct <w:r> children, so
    _fill's zip-by-run-order would leave their text untouched. Collapses the
    whole paragraph to one plain run, reusing the first run's formatting.
    """
    p = copy.deepcopy(proto_p)
    first_run = p.find(qn("w:r"))
    rpr = copy.deepcopy(first_run.find(qn("w:rPr"))) if first_run is not None else None

    for child in list(p):
        if child.tag in (qn("w:r"), qn("w:hyperlink")):
            p.remove(child)

    new_run = OxmlElement("w:r")
    if rpr is not None:
        new_run.append(rpr)
    new_t = OxmlElement("w:t")
    new_t.text = text
    new_t.set(qn("xml:space"), "preserve")
    new_run.append(new_t)
    p.append(new_run)
    return p


METRIC_PATTERN = r"\d[\d,.]*[%xX+kKmMbB]*"


def _highlight_terms(profile: dict, bank: dict) -> list:
    """
    Vocabulary to bold inline within bullet text -- the same tech/tool terms
    already listed in Technical Skills (split on "/" and "," and pulled out
    of parenthetical detail, so "Azure (AI Foundry, DevOps, ...)" yields
    "Azure" and "DevOps" as separate matchable terms), plus each bullet's own
    tags when short enough to plausibly appear as a literal phrase rather
    than an abstract category. Modeled on reference resumes that bold
    tool/framework names and quantified outcomes inline, not just tag them
    in a skills list.
    """
    terms = set()
    for items in profile.get("skills", {}).values():
        for item in items:
            paren = re.search(r"\((.*?)\)", item)
            base = re.sub(r"\(.*?\)", "", item)
            for part in re.split(r"[/,]", base):
                part = part.strip()
                if part:
                    terms.add(part)
            if paren:
                for sub in paren.group(1).split(","):
                    sub = sub.strip()
                    if sub:
                        terms.add(sub)

    for role in bank.get("roles", []):
        for b in role.get("bullets", []):
            for tag in b.get("tags", []):
                if len(tag.split()) <= 3:
                    terms.add(tag)
    for p in bank.get("projects", []):
        for tag in p.get("tags", []):
            if len(tag.split()) <= 3:
                terms.add(tag)

    return sorted(terms, key=len, reverse=True)


def _build_highlight_re(terms: list):
    """Single regex matching either a quantified metric (25M, 96%, 8, ...)
    or one of `terms`, longest term first so e.g. "Node.js" wins over "Node".
    Boundaries check for a non-alphanumeric neighbor rather than \\b, so
    terms containing punctuation (C++, ASP.NET) still match correctly."""
    alt = "|".join(re.escape(t) for t in terms if t)
    inner = f"(?:{METRIC_PATTERN})|(?:{alt})" if alt else METRIC_PATTERN
    return re.compile(rf"(?<![A-Za-z0-9])(?:{inner})(?![A-Za-z0-9])", re.IGNORECASE)


def _fill_bullet(proto_p, text: str, highlight_re):
    """
    Like _fill for a single-run bullet paragraph, but bolds each
    highlight_re match by splitting the one template run into several runs
    along match boundaries, cloning the original run's formatting for each
    and adding bold only to the matched segments.
    """
    p = copy.deepcopy(proto_p)
    run = p.find(qn("w:r"))
    rpr_template = run.find(qn("w:rPr"))
    idx = list(p).index(run)
    p.remove(run)

    segments = []
    pos = 0
    for m in highlight_re.finditer(text):
        if m.start() > pos:
            segments.append((text[pos:m.start()], False))
        segments.append((m.group(), True))
        pos = m.end()
    if pos < len(text) or not segments:
        segments.append((text[pos:], False))

    for offset, (segment, bold) in enumerate(segments):
        r = OxmlElement("w:r")
        rpr = copy.deepcopy(rpr_template) if rpr_template is not None else OxmlElement("w:rPr")
        if bold and rpr.find(qn("w:b")) is None:
            rpr.append(OxmlElement("w:b"))
        r.append(rpr)
        t = OxmlElement("w:t")
        t.text = segment
        t.set(qn("xml:space"), "preserve")
        r.append(t)
        p.insert(idx + offset, r)
    return p


def _build_project_header(proto_p, doc, title: str, stack: str, content_width_twips: int,
                           link_url: str = None, link_label: str = None):
    """
    Fill the project header's two template runs (title, " | stack") as
    plain text, then -- if link_url is given -- append a right-tab-stopped,
    hyperlinked label (e.g. "GitHub" or "Publication") flush against the
    page's right edge. Matches reference-resume style: the project title
    itself stays plain, a small link tag sits far right on the same line,
    rather than turning the whole title blue.
    """
    p = copy.deepcopy(proto_p)
    pPr = p.find(qn("w:pPr"))
    tabs = pPr.find(qn("w:tabs"))
    if tabs is None:
        tabs = OxmlElement("w:tabs")
        pPr.append(tabs)
    tab_def = OxmlElement("w:tab")
    tab_def.set(qn("w:val"), "right")
    tab_def.set(qn("w:pos"), str(content_width_twips))
    tabs.append(tab_def)

    runs = p.findall(qn("w:r"))
    for run, text in zip(runs, [title, f"  |  {stack}"]):
        t = run.find(qn("w:t"))
        t.text = text
        t.set(qn("xml:space"), "preserve")

    if link_url and link_label:
        stack_rpr = runs[1].find(qn("w:rPr"))

        tab_run = OxmlElement("w:r")
        if stack_rpr is not None:
            tab_run.append(copy.deepcopy(stack_rpr))
        tab_run.append(OxmlElement("w:tab"))
        p.append(tab_run)

        link_rpr = copy.deepcopy(stack_rpr) if stack_rpr is not None else OxmlElement("w:rPr")
        existing_color = link_rpr.find(qn("w:color"))
        if existing_color is not None:
            link_rpr.remove(existing_color)
        color = OxmlElement("w:color")
        color.set(qn("w:val"), "0563C1")
        underline = OxmlElement("w:u")
        underline.set(qn("w:val"), "single")
        link_rpr.append(color)
        link_rpr.append(underline)

        link_run = OxmlElement("w:r")
        link_run.append(link_rpr)
        t = OxmlElement("w:t")
        t.text = link_label
        t.set(qn("xml:space"), "preserve")
        link_run.append(t)

        r_id = doc.part.relate_to(link_url, RT.HYPERLINK, is_external=True)
        hyperlink = OxmlElement("w:hyperlink")
        hyperlink.set(qn("r:id"), r_id)
        hyperlink.append(link_run)
        p.append(hyperlink)

    return p


def _clear_body_and_get_inserter(doc):
    """
    Remove the template's own content paragraphs (we only wanted its
    formatting), keeping sectPr (page setup) intact, and return a function
    that appends new paragraphs in order just before sectPr.
    """
    body = doc.element.body
    for p_element in body.findall(qn("w:p")):
        body.remove(p_element)
    sect_pr = body.find(qn("w:sectPr"))

    def insert(p_element):
        sect_pr.addprevious(p_element)

    return insert


def _group_by_role(bank: dict, approved_by_id: dict) -> list:
    """Roles in bank order, each with only its approved bullets' tailored text."""
    groups = []
    for role in bank.get("roles", []):
        bullets = [
            {"id": b["id"], "tier": b.get("tier", "supporting"), "text": text}
            for b in role.get("bullets", []) if b["id"] in approved_by_id
            for text in approved_by_id[b["id"]]
        ]
        if bullets:
            groups.append({
                "role": role.get("role", ""), "company": role.get("company", ""),
                "location": role.get("location", ""),
                "dates": role.get("dates", ""), "bullets": bullets,
            })
    return groups


def _group_projects(bank: dict, approved_by_id: dict) -> list:
    groups = []
    for p in bank.get("projects", []):
        if p["id"] in approved_by_id:
            stack = p.get("stack") or ", ".join(p.get("tags", []))
            groups.append({
                "title": p.get("title", ""), "stack": stack,
                "github": p.get("github", ""), "publication": p.get("publication", ""),
                "bullets": [
                    {"id": p["id"], "tier": p.get("tier", "supporting"), "text": text}
                    for text in approved_by_id[p["id"]]
                ],
            })
    return groups


def _estimate_lines(role_groups: list, project_groups: list, profile: dict) -> float:
    """
    Rough line-count estimate for the one-page heuristic: 1 line per
    heading/skill/education line, plus ceil(chars / chars-per-line) per
    bullet. This is intentionally approximate (no real layout engine
    available here) -- good enough to catch "way over a page", not a
    pixel-accurate check.
    """
    lines = 2  # name + contact
    lines += 1 + len(profile.get("skills", {}))  # "Technical Skills" heading + one line per category
    lines += 1  # "Professional Experience" heading
    for g in role_groups:
        lines += 1  # role header line
        for b in g["bullets"]:
            lines += max(1, -(-len(b["text"]) // PAGE_CONTENT_WIDTH_CHARS_AT_8_5PT))
    if project_groups:
        lines += 1  # "Projects" heading
        for g in project_groups:
            lines += 1  # project header line
            for b in g["bullets"]:
                lines += max(1, -(-len(b["text"]) // PAGE_CONTENT_WIDTH_CHARS_AT_8_5PT))
    lines += 1 + 2 * len(profile.get("education", []))  # "Education" heading + 2 lines per entry
    return lines


def _max_lines() -> float:
    avg_line_height_pt = 8.5 * 1.35  # font size * typical single-line-spacing multiplier
    return PAGE_CONTENT_HEIGHT_PT / avg_line_height_pt


def _drop_weakest_bullet(role_groups: list, project_groups: list) -> bool:
    """
    Drop one bullet, preferring reserve tier over supporting over anchor,
    and preferring projects over experience (experience carries more weight
    for a JD match). Returns False if nothing left to drop.
    """
    tier_priority = {"reserve": 0, "supporting": 1, "anchor": 2}

    candidates = []
    for gi, g in enumerate(project_groups):
        for bi, b in enumerate(g["bullets"]):
            candidates.append((tier_priority.get(b["tier"], 1), 0, gi, bi, "project"))
    for gi, g in enumerate(role_groups):
        for bi, b in enumerate(g["bullets"]):
            candidates.append((tier_priority.get(b["tier"], 1), 1, gi, bi, "role"))

    if not candidates:
        return False

    candidates.sort(key=lambda c: (c[0], c[1]))
    _, _, gi, bi, kind = candidates[0]
    groups = project_groups if kind == "project" else role_groups
    dropped = groups[gi]["bullets"].pop(bi)
    print(f"  [DROPPED to fit one page, tier={dropped['tier']}] {dropped['id']}: {dropped['text']}")
    if not groups[gi]["bullets"]:
        groups.pop(gi)
    return True


def _build_doc(role_groups: list, project_groups: list, profile: dict, bank: dict, template_path: str):
    doc, protos, content_width_twips = _load_protos(template_path)
    insert = _clear_body_and_get_inserter(doc)
    highlight_re = _build_highlight_re(_highlight_terms(profile, bank))

    insert(_fill(protos["name"], [profile.get("name", "")]))
    contact_parts = [profile.get("email", ""), profile.get("phone", ""), profile.get("location", "")]
    contact_parts += [v for v in profile.get("links", {}).values() if v]
    insert(_fill_single_run(protos["contact"], "  |  ".join(p for p in contact_parts if p)))

    if profile.get("skills"):
        insert(_fill(protos["section"], ["Technical Skills"]))
        for category, items in profile["skills"].items():
            insert(_fill(protos["skill"], [f"{category}: ", ", ".join(items)]))

    if role_groups:
        insert(_fill(protos["section"], ["Professional Experience"]))
        for g in role_groups:
            company_line = f"{g['company']}, {g['location']}" if g.get("location") else g["company"]
            insert(_fill(protos["role_header"], [g["role"], "  |  ", company_line, f"\t{g['dates']}"]))
            for b in g["bullets"]:
                insert(_fill_bullet(protos["bullet"], b["text"], highlight_re))

    if project_groups:
        insert(_fill(protos["section"], ["Projects"]))
        for g in project_groups:
            link_url = g.get("publication") or g.get("github")
            link_label = "Publication" if g.get("publication") else ("GitHub" if g.get("github") else None)
            header_p = _build_project_header(
                protos["project_header"], doc, g["title"], g["stack"], content_width_twips,
                link_url=link_url, link_label=link_label,
            )
            insert(header_p)
            for b in g["bullets"]:
                insert(_fill_bullet(protos["bullet"], b["text"], highlight_re))

    if profile.get("education"):
        insert(_fill(protos["section"], ["Education"]))
        for edu in profile["education"]:
            insert(_fill(protos["edu_school"], [edu.get("school", ""), f", {edu.get('location', '')}", f"\t{edu.get('dates', '')}"]))
            insert(_fill(protos["edu_degree"], [edu.get("degree", ""), ""]))

    return doc


def _count_pages_exact(docx_path: str, pdf_dir: str = None) -> int | None:
    """
    Convert to PDF with LibreOffice and count real pages. Returns None (not
    a failure) if soffice isn't installed, so callers can fall back to the
    heuristic -- this keeps the pipeline working in environments without
    LibreOffice, just less precisely.

    If pdf_dir is given, the PDF is written there instead of a throwaway
    temp dir -- render_resume uses this so the last iteration's page-count
    check also produces the actual PDF artifact, instead of converting
    twice.
    """
    if shutil.which("soffice") is None:
        return None

    with tempfile.TemporaryDirectory() as tmp_dir:
        out_dir = pdf_dir or tmp_dir
        result = subprocess.run(
            ["soffice", "--headless", "--convert-to", "pdf", "--outdir", out_dir, docx_path],
            capture_output=True, timeout=60,
        )
        if result.returncode != 0:
            return None

        from pypdf import PdfReader

        pdf_name = os.path.splitext(os.path.basename(docx_path))[0] + ".pdf"
        pdf_path = os.path.join(out_dir, pdf_name)
        if not os.path.exists(pdf_path):
            return None
        return len(PdfReader(pdf_path).pages)


def render_resume(approved_bullets: list, output_slug: str,
                   bank_path: str = BANK_PATH, profile_path: str = PROFILE_PATH,
                   template_path: str = TEMPLATE_PATH) -> str:
    """
    Render approved bullets into a docx resume, cloning formatting from
    template_path. Drops lowest-priority bullets, re-rendering each time,
    until the actual page count is 1 (or the heuristic estimate, if
    LibreOffice isn't available). Returns the PDF path (what's actually
    submitted -- consistent rendering on the reader's end, no font
    substitution risk) if LibreOffice converted one; falls back to the docx
    path otherwise, so this still works without LibreOffice installed.
    """
    with open(bank_path) as f:
        bank = json.load(f)
    with open(profile_path) as f:
        profile = json.load(f)

    approved_by_id = {}
    for b in approved_bullets:
        approved_by_id.setdefault(b["id"], []).append(b["tailored_text"])
    role_groups = _group_by_role(bank, approved_by_id)
    project_groups = _group_projects(bank, approved_by_id)

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    output_path = os.path.join(OUTPUT_DIR, f"{output_slug}.docx")

    pdf_path = os.path.join(OUTPUT_DIR, f"{output_slug}.pdf")
    max_lines = _max_lines()
    while True:
        doc = _build_doc(role_groups, project_groups, profile, bank, template_path)
        doc.save(output_path)

        pages = _count_pages_exact(output_path, pdf_dir=OUTPUT_DIR)
        overflowing = pages > 1 if pages is not None else (
            _estimate_lines(role_groups, project_groups, profile) > max_lines
        )
        if not overflowing:
            break
        if not _drop_weakest_bullet(role_groups, project_groups):
            break

    return pdf_path if os.path.exists(pdf_path) else output_path


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 3:
        print("Usage: python renderer.py <path_to_reviewed_bullets.json> <output_slug>")
        sys.exit(1)

    with open(sys.argv[1]) as f:
        approved_input = json.load(f)

    path = render_resume(approved_input, sys.argv[2])
    print(f"\nResume written to {path}")
