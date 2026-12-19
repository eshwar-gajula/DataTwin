"""Generate the optional Word guide with python-docx installed.

Install python-docx in your environment, then run from the project root using
python docs/_build_project_guide.py.
"""

from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "DATATWIN_PROJECT_GUIDE.docx"
NAVY = "123047"
TEAL = "147D80"
PALE = "EAF3F4"
INK = "263746"
MUTED = "566B79"


def shade(cell, color):
    properties = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), color)
    properties.append(shd)


def set_cell_margins(cell, top=95, start=115, bottom=95, end=115):
    tc = cell._tc
    tc_pr = tc.get_or_add_tcPr()
    margins = OxmlElement("w:tcMar")
    for edge, value in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        node = OxmlElement(f"w:{edge}")
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")
        margins.append(node)
    tc_pr.append(margins)


def set_repeat_table_header(row):
    tr_pr = row._tr.get_or_add_trPr()
    repeat = OxmlElement("w:tblHeader")
    repeat.set(qn("w:val"), "true")
    tr_pr.append(repeat)


def set_keep_with_next(paragraph):
    paragraph.paragraph_format.keep_with_next = True


def add_bullet(doc, text, level=0):
    p = doc.add_paragraph(style="List Bullet" if level == 0 else "List Bullet 2")
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.left_indent = Inches(0.22 if level == 0 else 0.42)
    p.paragraph_format.first_line_indent = Inches(-0.16)
    r = p.add_run(text)
    r.font.size = Pt(9.5)
    r.font.color.rgb = RGBColor.from_string(INK)
    return p


def add_section_heading(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(7)
    p.paragraph_format.space_after = Pt(3)
    set_keep_with_next(p)
    r = p.add_run(text)
    r.bold = True
    r.font.name = "Aptos Display"
    r.font.size = Pt(13)
    r.font.color.rgb = RGBColor.from_string(TEAL)
    return p


def add_body(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(5)
    p.paragraph_format.line_spacing = 1.08
    r = p.add_run(text)
    r.font.size = Pt(10.5)
    r.font.color.rgb = RGBColor.from_string(INK)
    return p


def add_stack_table(doc):
    rows = [
        ("React", "Builds the visual interface from reusable parts; it powers the upload, preview, comparison, and review screens."),
        ("TypeScript", "Adds clear types to the browser code; it helps keep page data and API requests consistent."),
        ("Vite", "Runs the frontend during development and creates the browser files used by the app."),
        ("Python", "The language used for DataTwin's file handling, comparison rules, API, jobs, and reports."),
        ("FastAPI + Uvicorn", "FastAPI defines the web API; Uvicorn runs the Python app so the interface can send it requests."),
        ("Pydantic", "Checks incoming settings and API data so invalid values receive clear validation errors."),
        ("Pandas, NumPy + OpenPyXL", "Pandas reads and works with tables; NumPy supports value handling; OpenPyXL reads Excel workbooks without running formulas."),
        ("SQLAlchemy, SQLite + Alembic", "SQLAlchemy connects the app to its database; SQLite stores local metadata; Alembic applies database structure updates."),
        ("Indexed JSON Lines", "A compact results format stores comparison details in separate files with an index for quick page-by-page review."),
        ("RapidFuzz", "Optional text-similarity suggestions can point a reviewer to possible matches. Suggestions are never accepted automatically."),
        ("Argon2, secure sessions + CSRF", "In hosted mode, Argon2 protects passwords, secure sessions manage sign-in, and CSRF checks help protect changes."),
        ("Pytest, Hypothesis, Vitest + Playwright", "Automated checks cover backend rules, edge cases, frontend behavior, and browser workflows."),
        ("Ruff + Mypy", "Ruff checks Python style and common mistakes; Mypy checks Python type consistency."),
    ]
    table = doc.add_table(rows=1, cols=2)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    table.columns[0].width = Inches(1.78)
    table.columns[1].width = Inches(5.25)
    hdr = table.rows[0]
    set_repeat_table_header(hdr)
    for i, label in enumerate(("Tool", "What it means and how DataTwin uses it")):
        cell = hdr.cells[i]
        cell.width = table.columns[i].width
        shade(cell, NAVY)
        set_cell_margins(cell, 90, 120, 90, 120)
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(0)
        r = p.add_run(label)
        r.bold = True
        r.font.size = Pt(9)
        r.font.color.rgb = RGBColor(255, 255, 255)
    for idx, (name, definition) in enumerate(rows):
        cells = table.add_row().cells
        for cell in cells:
            set_cell_margins(cell)
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            if idx % 2 == 0:
                shade(cell, PALE)
        cells[0].width = table.columns[0].width
        cells[1].width = table.columns[1].width
        for cell, value, bold in ((cells[0], name, True), (cells[1], definition, False)):
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.0
            r = p.add_run(value)
            r.bold = bold
            r.font.size = Pt(9.1)
            r.font.color.rgb = RGBColor.from_string(TEAL if bold else INK)
    return table


def add_footer(section):
    footer = section.footer
    p = footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(3)
    r = p.add_run("DATATWIN  •  PROJECT OVERVIEW  •  NOVEMBER 2026")
    r.font.name = "Aptos"
    r.font.size = Pt(8)
    r.font.color.rgb = RGBColor.from_string(MUTED)


doc = Document()
sec = doc.sections[0]
sec.top_margin = Inches(0.55)
sec.bottom_margin = Inches(0.55)
sec.left_margin = Inches(0.72)
sec.right_margin = Inches(0.72)
add_footer(sec)

normal = doc.styles["Normal"]
normal.font.name = "Aptos"
normal.font.size = Pt(9.5)
normal.font.color.rgb = RGBColor.from_string(INK)
normal.paragraph_format.space_after = Pt(4)

# Cover and overview
p = doc.add_paragraph(style="Title")
p.paragraph_format.space_before = Pt(3)
p.paragraph_format.space_after = Pt(1)
r = p.add_run("DataTwin Project Guide")
r.font.name = "Aptos Display"
r.font.size = Pt(25)
r.font.color.rgb = RGBColor(0, 0, 0)

p = doc.add_paragraph()
p.paragraph_format.space_after = Pt(8)
r = p.add_run("Project overview and full workbench walkthrough")
r.font.size = Pt(12)
r.font.color.rgb = RGBColor.from_string(TEAL)

add_section_heading(doc, "1 Introduction")
add_body(doc, "DataTwin is a local-first workbench for comparing CSV and Excel files. It helps a person see which records were added, removed, changed, unchanged, or need review. Users can map fields, choose matching keys, inspect results, record decisions, and export reports. Files and results are kept in the configured DataTwin data folder; the app does not send dataset content to external APIs.")

add_section_heading(doc, "2 Real-life use")
add_body(doc, "Use DataTwin when you receive two versions of a business file and need a careful, repeatable way to understand what changed. For example:")
add_bullet(doc, "Compare monthly customer, supplier, product, stock, or finance exports.")
add_bullet(doc, "Check data before or after moving records between business systems.")
add_bullet(doc, "Review updates from different teams or systems and prepare an audit-friendly report.")
add_body(doc, "It is useful wherever people currently compare spreadsheets by hand. A reviewer should decide how to resolve uncertain records, especially when the data affects payments, compliance, or customer access.")

add_section_heading(doc, "3 What makes DataTwin different")
add_bullet(doc, "Local-first handling: files are processed by the project on the configured machine; dataset values are not sent to an external AI service.")
add_bullet(doc, "Transparent matching: exact matching with selected unique keys is the default, and field normalization is configurable.")
add_bullet(doc, "Honest ambiguity: blank or repeated keys are marked for review instead of being paired arbitrarily. Exact duplicate rows are tracked separately.")
add_bullet(doc, "Human control: optional fuzzy text suggestions are bounded and require a person to review them; they do not automatically match records.")
add_bullet(doc, "Traceable work: decisions, comparison history, and downloadable reports help explain what was reviewed.")
add_body(doc, "DataTwin uses explicit comparison rules; it does not use natural-language processing or a trained machine-learning model to decide record matches.")

# Stack
doc.add_page_break()
p = doc.add_paragraph()
p.paragraph_format.space_after = Pt(3)
r = p.add_run("4 Technology used")
r.bold = True
r.font.name = "Aptos Display"
r.font.size = Pt(18)
r.font.color.rgb = RGBColor.from_string(NAVY)
add_body(doc, "Each item has a specific job in the application:")
add_stack_table(doc)
add_body(doc, "The full workbench supports local operation and an optional protected hosted mode.")

# Full workbench walkthrough
doc.add_page_break()
add_section_heading(doc, "5 Full workbench walkthrough")
add_body(doc, "The same workbench handles the complete comparison and review workflow.")
add_bullet(doc, "Upload two CSV or XLSX files and inspect their schemas and preview rows.")
add_bullet(doc, "Map fields, choose stable matching keys, and check for blank or repeated keys in preflight.")
add_bullet(doc, "Run the comparison and review added, removed, modified, unchanged, and ambiguous records.")
add_bullet(doc, "Save review decisions and export CSV, JSON, or HTML reports.")
add_body(doc, "Optional fuzzy suggestions can help reviewers investigate unmatched records. A reviewer must decide whether a suggested pair belongs together.")

doc.core_properties.title = "DataTwin Project Guide"
doc.core_properties.subject = "Plain-language project overview, technology stack, and full workbench walkthrough"
doc.core_properties.author = "DataTwin Project"
doc.save(OUT)
print(OUT)
