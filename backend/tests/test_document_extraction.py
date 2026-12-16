"""Tests of real parser output and local failure classification."""

from __future__ import annotations

from pathlib import Path
from zipfile import ZipFile

import pytest
from app.core.config import Settings
from app.intelligence.extraction import ExtractionError, extract_document
from pypdf import PdfWriter
from pypdf.generic import ContentStream, DecodedStreamObject, DictionaryObject, NameObject


def test_pdf_geometry_native_text_and_scanned_page(tmp_path: Path) -> None:
    source = tmp_path / "input.pdf"
    writer = PdfWriter()
    page = writer.add_blank_page(width=216, height=288)
    page[NameObject("/Resources")] = DictionaryObject(
        {
            NameObject("/Font"): DictionaryObject(
                {
                    NameObject("/F1"): DictionaryObject(
                        {
                            NameObject("/Type"): NameObject("/Font"),
                            NameObject("/Subtype"): NameObject("/Type1"),
                            NameObject("/BaseFont"): NameObject("/Helvetica"),
                        }
                    )
                }
            )
        }
    )
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 20 150 Td (A synthetic document extraction passage.) Tj ET")
    page.replace_contents(ContentStream(stream, writer))
    writer.add_blank_page(width=216, height=288)
    writer.write(source)
    original = source.read_bytes()
    pdf = extract_document(source, "pdf", settings=Settings(_env_file=None))
    assert source.read_bytes() == original
    assert pdf.page_count == 2
    assert pdf.pages[0].width == 216
    assert "synthetic document" in (pdf.pages[0].native_text or "")
    assert pdf.pages[0].ocr_text is None
    assert pdf.pages[1].is_scanned
    assert pdf.ocr_failures[0]["code"] == "OCR_UNAVAILABLE"


def test_docx_layout_and_order(tmp_path: Path) -> None:
    source = tmp_path / "input.docx"
    with ZipFile(source, "w") as package:
        package.writestr(
            "word/document.xml",
            """<w:document
            xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>
            <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Results</w:t></w:r></w:p>
            <w:tbl><w:tr><w:tc><w:p><w:r><w:t>Value</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
            <w:p><w:r><w:t>Final observation</w:t></w:r></w:p>
            </w:body></w:document>""",
        )
    parsed = extract_document(source, "docx", settings=Settings(_env_file=None))
    assert parsed.pages[0].text.index("Results") < parsed.pages[0].text.index("Value")
    assert parsed.pages[0].text.index("Value") < parsed.pages[0].text.index("Final observation")
    assert parsed.pages[0].headings


@pytest.mark.parametrize(
    ("kind", "content"), [("txt", b"\xff"), ("json", b"{broken"), ("csv", b'"open')]
)
def test_malformed_text_input_fails(tmp_path: Path, kind: str, content: bytes) -> None:
    source = tmp_path / "input"
    source.write_bytes(content)
    with pytest.raises(ExtractionError):
        extract_document(source, kind, settings=Settings(_env_file=None))
