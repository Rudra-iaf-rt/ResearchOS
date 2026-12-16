# WP-9.5 Full-text research search

PostgreSQL ranks passage text and metadata fields using its simple text-search configuration. The passage index uses GIN. The workspace endpoint accepts project, folder, document type, year and current processing-status filters, with pagination and relevance or recent ordering. The browser Files page exposes query, snippets, pagination and extracted-source navigation.

The database integration suite verifies passage matching and page provenance. Search highlights terms in the displayed snippet. Metadata-only matching and representative-corpus latency require further qualification.
