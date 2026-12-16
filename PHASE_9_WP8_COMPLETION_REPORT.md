# WP-9.8 Dataset versions

Dataset records may be linked to workspace projects and experiments. Attach an already uploaded CSV, JSON or TXT file to create an immutable version. Version creation verifies the original checksum and preserves the binary for the existing download route. The API exposes history and compares schema, checksum, statistics and size. CSV inspection bounds rows and preview size and captures observed column types and missing counts.

The integration test verified CSV statistics and attachment replay. ZIP dataset intake and a dedicated browser editing and comparison workflow remain open. Archive bytes are outside the supported dataset upload contract.
