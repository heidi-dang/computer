# Project status

Batch F ELK: implementation cc69d2f91eff59dcf05dece687f962410fd3886c. Verified runs 51892424698 and 51892441535: npm gitHead matches elkjs 0.12.2 source 4ef2a1def157aab8a5ba6ae0807f888c982f8f7d; Java/Gradle build and 43 upstream tests passed in both. Raw engine 1639925 bytes; Terser 1552099 bytes; budget 921600 failed. Eclipse ELK pinned to b00ee8ada86fbb0ee19b107a4f26c81886d9da44. New compiler optimization and per-algorithm parity experiment pending CI. No integration or release. Metadata elimination may change semantics; reject if parity fails. Snapshot Maven dependency remains unpinned.

Weights: provenance 15/15, compilation 25/25, size 0/25, integration 0/20, final regression and CI 0/15. Verified 40/100 (+40 from initial checkpoint). Next inspect exact-SHA CI, fix parity or compiler failures, investigate genuine GWT fragmentation if still oversized, integrate only qualified engine.
