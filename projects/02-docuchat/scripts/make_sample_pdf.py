"""Write docs/sample.pdf: a short PDF with our own text, to try the API in seconds.

uv run python scripts/make_sample_pdf.py
"""

from datetime import UTC, datetime
from pathlib import Path

from fpdf import FPDF

FIXED_DATE = datetime(2026, 12, 21, tzinfo=UTC)

PAGES = [
    (
        "DocuChat sample - page 1: what it does",
        "DocuChat lets you upload PDF files and ask questions about them. "
        "Each PDF is split into pieces of about one thousand characters. "
        "Every piece remembers the page it came from, so an answer can cite its source. "
        "Pieces are turned into vectors with an embedding model and stored in PostgreSQL.",
    ),
    (
        "Page 2: how search works",
        "A question is turned into a vector with the same model. "
        "The database returns the pieces whose vectors point in the closest direction, "
        "measured with cosine distance. An HNSW index makes this fast: it walks a graph "
        "of neighbours instead of comparing the question with every stored piece.",
    ),
    (
        "Page 3: a recipe, to test that search tells topics apart",
        "To make a simple tomato sauce, warm olive oil in a pan, add chopped garlic, "
        "then crushed tomatoes and a pinch of salt. Let it simmer for twenty minutes, "
        "stirring now and then, and finish with fresh basil.",
    ),
]


def build(path: Path) -> None:
    pdf = FPDF()
    pdf.set_title("DocuChat sample")
    pdf.set_creation_date(FIXED_DATE)  # same bytes on every run
    for title, body in PAGES:
        pdf.add_page()
        pdf.set_font("Helvetica", style="B", size=14)
        pdf.multi_cell(0, 8, title)
        pdf.ln(4)
        pdf.set_font("Helvetica", size=11)
        pdf.multi_cell(0, 6, body)
    path.parent.mkdir(exist_ok=True)
    pdf.output(str(path))


if __name__ == "__main__":
    target = Path(__file__).resolve().parent.parent / "docs" / "sample.pdf"
    build(target)
    print(f"Wrote {target} ({target.stat().st_size} bytes, {len(PAGES)} pages)")
