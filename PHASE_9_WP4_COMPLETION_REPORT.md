# WP-9.4 Page indexing and sources

Passages retain file, workspace, run, page, section, extraction method and provenance. Exact offsets are recorded when the normalized passage also exists verbatim in page text. A zero-width offset denotes an unavailable span. A run's pages remain addressable after later runs become current. Query paths exclude deleted source files.

The Files panel exposes run selection and source page text. The panel provides an original-PDF page link using the browser PDF page fragment. Actual PDF-viewer navigation remains unverified. Tests cover version changes and page retrieval across workspace boundaries.
