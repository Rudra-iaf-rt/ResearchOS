# WP-9.2 PDF processing and text extraction

The existing file record supplies the source. Processing streams a checksum-verified copy to a temporary file, invokes the parser with an execution deadline, and persists a new run and its page records. The original bytes stay in storage. PDF geometry, basic structure and scanned-page detection are supported. PDF native and OCR text are stored separately. DOCX extracts ordered headings, paragraphs and table rows. TXT, CSV and JSON use bounded text reads and reject malformed input.

Verification includes a generated PDF with selectable text and a blank page, ordered DOCX content and invalid TXT, JSON and CSV fixtures. Tesseract is configurable and live OCR remains unverified. PDF OCR currently uses an embedded image. Page rasterization and deployment-level memory qualification remain open.
