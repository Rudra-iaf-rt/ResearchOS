# WP-9.6 Embeddings and hybrid retrieval

Processing uses the existing provider interface and persists passage-linked vectors with provider and model identity. Disabled configuration preserves the lexical result. Semantic search ranks current vectors, and hybrid search combines lexical and semantic ranks with reciprocal-rank fusion. Reprocess a file after changing provider or model. HTTP credentials come from backend settings.

Local hash-provider retrieval passed an integration test. The hash model is deterministic and only a development baseline. Live HTTP embedding quality, outage drills, and larger-workspace scaling remain unverified. Cosine ranking reads at most 10,000 matching vectors and currently uses no approximate-nearest-neighbor index.
