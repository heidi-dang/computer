# Project status

Batch F ELK: implementation cc69d2f91eff59dcf05dece687f962410fd3886c. Verified runs 51892424698 and 51892441535: npm gitHead matches elkjs 0.12.2 source 4ef2a1def157aab8a5ba6ae0807f888c982f8f7d; Java/Gradle build and 43 upstream tests passed in both. Raw engine 1639925 bytes; Terser 1552099 bytes; budget 921600 failed. Eclipse ELK pinned to b00ee8ada86fbb0ee19b107a4f26c81886d9da44. New compiler optimization and per-algorithm parity experiment pending CI. No integration or release. Metadata elimination may change semantics; reject if parity fails. Snapshot Maven dependency remains unpinned.

Weights: provenance 15/15, compilation 25/25, size 0/25, integration 0/20, final regression and CI 0/15. Verified 40/100 (+40 from initial checkpoint). Next inspect exact-SHA CI, fix parity or compiler failures, investigate genuine GWT fragmentation if still oversized, integrate only qualified engine.

Runs 51893494500 and 51893513091: 40 passed, 3 failed due to class metadata removal changing exception names. Restored metadata; optimize level 9 retained. Retest pending. No gate or test weakened. Verified 40/100 unchanged.

Exact baseline 09cb9bce97ee34db2998a8a0aade7d3a60fa7ac4: runs 51894165848 and 51894165795 failed; backend security passed. MrTree upstream 9333d76 changes routing and metadata after elkjs 0.12.2. Restore only Tree.melk and EdgeRouter.java from its parent d0303ed with exact pre/post blob checks; add 32 directional/length/spacing geometry parity cases against npm reference. Full metadata, algorithm parity and 921600-byte gate retained. Qualification pending; verified 40/100 unchanged. Overall project scope unknown.
