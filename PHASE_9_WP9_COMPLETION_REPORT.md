# WP-9.9 Processing orchestration

The workspace job API enqueues, lists and cancels queued work. Enable the existing optional worker flag to start the in-process poller and auto-enqueue on upload. The worker claims jobs with PostgreSQL row locks, gives each worker a unique lease owner, and commits results and terminal job status together. Expired claims can be reclaimed. Failed processing runs preserve the prior current result. The manual runs endpoint remains available for explicit processing and diagnostic use.

An integration test verifies enqueue replay, reclaim of an expired worker lease, retry after an injected storage outage, and completion with structured analysis and embeddings. Running cancellation, per-stage live progress, process-kill and provider-outage rehearsals, browser queue controls and deployment soak are open.
