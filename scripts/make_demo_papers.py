"""Build the sample paper PDFs used by `citefind demo --papers`.

Maintainers only: run it after editing citefind/demo_papers/library.yaml.

    pip install fpdf2
    python scripts/make_demo_papers.py

Each entry in `pages` becomes exactly one PDF page, so the page numbers in
the demo and its eval questions stay fixed.
"""

from datetime import datetime, timezone
from pathlib import Path

import yaml
from fpdf import FPDF

HERE = Path(__file__).resolve().parent.parent / "citefind" / "demo_papers"
NOTE = "Sample paper written for the Citefind demo. The study, authors and data are invented."
FIXED_DATE = datetime(2024, 1, 1, tzinfo=timezone.utc)  # same bytes on every run


def build(paper: dict) -> Path:
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=False)
    pdf.set_margins(22, 22, 22)
    pdf.set_title(paper["title"])
    pdf.set_author("; ".join(paper["authors"]))
    pdf.set_subject(f'{paper["venue"]} ({paper["year"]}). {NOTE}')
    pdf.set_creator("citefind scripts/make_demo_papers.py")
    pdf.set_creation_date(FIXED_DATE)

    for number, text in enumerate(paper["pages"], 1):
        pdf.add_page()
        if number == 1:
            pdf.set_font("Times", "B", 16)
            pdf.multi_cell(0, 7.5, paper["title"], align="C", new_x="LMARGIN", new_y="NEXT")
            pdf.ln(2)
            pdf.set_font("Times", "", 12)
            pdf.multi_cell(0, 6, ", ".join(paper["authors"]), align="C", new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("Times", "I", 11)
            pdf.multi_cell(0, 6, f'{paper["venue"]}, {paper["year"]}', align="C", new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("Helvetica", "", 8.5)
            pdf.set_text_color(120, 120, 120)
            pdf.multi_cell(0, 5, NOTE, align="C", new_x="LMARGIN", new_y="NEXT")
            pdf.set_text_color(0, 0, 0)
            pdf.ln(6)
        pdf.set_font("Times", "", 11.5)
        for para in text.strip().split("\n"):
            pdf.multi_cell(0, 6, para.strip(), align="J", new_x="LMARGIN", new_y="NEXT")
            pdf.ln(3)
        if pdf.get_y() > 275:
            raise SystemExit(f'{paper["file"]}: page {number} is too long to fit on one page')
        pdf.set_y(-16)
        pdf.set_font("Helvetica", "", 9)
        pdf.cell(0, 6, str(number), align="C")

    out = HERE / paper["file"]
    pdf.output(str(out))
    return out


def main() -> None:
    library = yaml.safe_load((HERE / "library.yaml").read_text())
    for paper in library["papers"]:
        out = build(paper)
        print(f"{out.name}: {len(paper['pages'])} pages, {out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
