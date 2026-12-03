# Vendored: accord_initiator.py

- Source: https://github.com/ioc-project/cognition-protocols
  (`protocols/accord/skills/accord-initiator/scripts/accord_initiator.py`, skill version 0.1.2)
- Commit: 25b09bfbbeda08e91ffad28e8b0480c82f88ded9
- License: Apache-2.0, Copyright 2026 Cisco Systems, Inc. and its affiliates (header kept in the file)
- sha256: d6d718d4a6035a7fd39840c50b419ed1b157c39c16cfa238d8f7bba7446b8722

Do not edit; re-vendor to update. `deadlang/cognition/accord.py` runs it as a CLI
(`sys.executable -s accord_initiator.py --state <tmp> ...`) with `ACCORD_EMBEDDING=off`, so similarity
is difflib and sentence-transformers is never needed. The file's hash is part of the Intent Contract's
`inputs_hash`, so re-vendoring marks an existing contract stale.
