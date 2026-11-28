"""Generate the synthetic PDF policy excerpt used in the corpus.

Run once: python scripts/make_sample_pdf.py
The output is committed so that PDF ingestion can be demonstrated without running this script.
"""

from __future__ import annotations

from pathlib import Path

import pymupdf

OUT = Path(__file__).resolve().parent.parent / "corpus" / "policy_001_hcc_documentation_guidelines.pdf"

PAGES = [
    [
        "Document-Type: Coding guideline excerpt (synthetic, non-authoritative)",
        "Synthetic-Data: yes",
        "",
        "Section 1. Diagnosis documentation for risk adjustment",
        "",
        "A condition may be submitted for risk adjustment only when it is documented in a face-to-face "
        "or qualifying telehealth encounter during the calendar year.",
        "",
        "The documentation must state the condition, its current status, and supporting evidence such as "
        "a laboratory value, a medication, or an examination finding.",
    ],
    [
        "Section 2. Diabetes with complications",
        "",
        "Type 2 diabetes with diabetic chronic kidney disease should be coded with the diabetes code that "
        "reflects the complication only when the treating provider links the two conditions explicitly in the note.",
        "",
        "Coders must not infer the linkage from co-occurring laboratory values alone.",
        "",
        "Coders must not assign any diagnosis code based on a medication list alone.",
    ],
]


def build(path: Path = OUT) -> Path:
    doc = pymupdf.open()
    for lines in PAGES:
        page = doc.new_page(width=612, height=792)
        y = 72
        for line in lines:
            if line:
                page.insert_text((72, y), line, fontsize=11, fontname="helv")
            y += 16 if line else 10
            if y > 740:
                break
    doc.save(path)
    doc.close()
    return path


if __name__ == "__main__":
    print(f"Wrote {build()}")
