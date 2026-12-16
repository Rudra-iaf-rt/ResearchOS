# WP-9.7 Structured analysis

Versioned analysis stores suggested values, original machine values, source pages and passages, method, confidence and review status. The server resolves references against the current run's actual passages. The API lists previous analyses and accepts individual approvals, edits or rejections. Reprocessing creates a new version. Disabled and failed analysis remain distinct from successful extraction.

An integration test exercises direct local extraction with a valid cited passage and subsequent approval. Live HTTP analysis and the full review interface remain unverified or unfinished.
