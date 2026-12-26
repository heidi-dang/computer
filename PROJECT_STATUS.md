# Project status

Batch F ELK: implementation cc69d2f91eff59dcf05dece687f962410fd3886c. Verified runs 51892424698 and 51892441535: npm gitHead matches elkjs 0.12.2 source 4ef2a1def157aab8a5ba6ae0807f888c982f8f7d; Java/Gradle build and 43 upstream tests passed in both. Raw engine 1639925 bytes; Terser 1552099 bytes; budget 921600 failed. Eclipse ELK pinned to b00ee8ada86fbb0ee19b107a4f26c81886d9da44. New compiler optimization and per-algorithm parity experiment pending CI. No integration or release. Metadata elimination may change semantics; reject if parity fails. Snapshot Maven dependency remains unpinned.

Weights: provenance 15/15, compilation 25/25, size 0/25, integration 0/20, final regression and CI 0/15. Verified 40/100 (+40 from initial checkpoint). Next inspect exact-SHA CI, fix parity or compiler failures, investigate genuine GWT fragmentation if still oversized, integrate only qualified engine.

Runs 51893494500 and 51893513091: 40 passed, 3 failed due to class metadata removal changing exception names. Restored metadata; optimize level 9 retained. Retest pending. No gate or test weakened. Verified 40/100 unchanged.

Exact baseline 09cb9bce97ee34db2998a8a0aade7d3a60fa7ac4: runs 51894165848 and 51894165795 failed; backend security passed. MrTree upstream 9333d76 changes routing and metadata after elkjs 0.12.2. Restore only Tree.melk and EdgeRouter.java from its parent d0303ed with exact pre/post blob checks; add 32 directional/length/spacing geometry parity cases against npm reference. Full metadata, algorithm parity and 921600-byte gate retained. Qualification pending; verified 40/100 unchanged. Overall project scope unknown.

Verified 9cb4640b55b8a275b1853d912251e407924fc6bd, runs 51897589937/51897589909: source restore, 43 upstream tests, strict metadata, 12 algorithm layouts and 32 MrTree cases passed; backend security passed. Raw 1638720, optimized 1550952 bytes; 629352 over 921600. Frontend still fails ELK chunk budget. Enable GWT compile report and preserve attribution on failed size qualification; no integration, no gate changes. Verified weights remain 40/100. Next use report to identify safe compiler/source reductions or genuine modular compilation.

## Release freeze and fixed acceptance weights
No new features; production deployment requires approval. Verified baseline c3aa1af7f6a3df664ea6f33de86b46dc098079d4: runs 51897907206/51897907235 failed size; backend checks passed; 43 upstream and 32 MrTree cases passed. Artifact 17892781554 downloaded; explicit GWT extra output directory now collected. Compare Terser 3 and 10 passes, select smaller candidate before unchanged strict parity and 921600-byte gate. No size improvement claimed until CI.

| Release gate | Verified / weight |
|---|---:|
| Backend dependency/security | 15/15 |
| ELK compatibility/compilation | 15/15 |
| Frontend production build/budgets | 0/20 |
| Authenticated MCP integration | 15/15 |
| Browser end-to-end | 10/10 |
| Final security/exact-SHA CI | 0/10 |
| Deployment/rollback readiness | 5/10 |
| Approved deployment/smoke test | 0/5 |
| Total | 60/100 |

Current score is 60/100 against the original 30/100 baseline. ELK-specific score remains 40/100 because the unchanged 921600-byte worker gate still fails. Local authenticated MCP and Chromium browser tests now cover the real API, stream, restart, and isolated SQLite credentials. Production build and release remain blocked; no deployment was attempted.

Runs 51898388539/51898388548: backend passed, frontend zero Svelte warnings/errors but size failed; engine stopped at sed delimiter error before compilation, no artifact. Replace sed with exact-count Python source transformation; retain compression experiment and all gates. Release 30/100, ELK 40/100 unchanged. Retest pending.

## Latest release-critical qualification
Baseline branch HEAD `1847ffa00e831ad8e17ef92e06e31ebc27a0aff2`; upstream elkjs `4ef2a1def157aab8a5ba6ae0807f888c982f8f7d`; Eclipse ELK `b00ee8ada86fbb0ee19b107a4f26c81886d9da44`. Environment: Node v24.24.0/npm 11.21.3, Python 3.13.18/uv 0.13.4, OpenJDK 17.0.15/Gradle 8.10, Chromium 159.0.8154.58. `npm ci` exited 0 (400 packages, zero audit findings); `uv sync --frozen --all-extras --group dev --no-install-project` exited 0 (97 locked packages). Pinned upstream `npm run build` and `npm test` exited 0; 43 tests passed. Exact-SHA ELK CI also passed 12 algorithm metadata/layout comparisons and 32 MrTree geometry comparisons before failing only the size gate.

Measured source worker: 1638720 bytes; Terser 5.44.1, 10 compression passes: 1550945 bytes, still 629345 bytes over the unchanged 921600-byte limit. Safe top-level Terser and pinned Closure Advanced experiments remained above the limit. A temporary GWT code-split proof emitted fragments of 237988, 1410421, and 11 bytes; the deferred fragment alone exceeds the limit. None of these experiments was integrated as a passing engine.

Local commands and results: `TMPDIR=/home/runner/workspace/qualification-lab/test-tmp /home/runner/workspace/.pythonlibs/bin/python -m pytest -q tests/test_agent_environment_security.py tests/test_auth_config_security.py tests/test_capability_os_control_security.py tests/test_capability_os_qualification_security.py tests/test_mcp_streamable_http_integration.py tests/test_mcp_traffic_api.py tests/test_capability_os_mcp_remote_auth.py` exited 0 (37 passed, 2 subtests passed). `node --test scripts/precache.test.mjs tests/mermaid-elk-worker.test.mjs` exited 0 (3 passed); `npm run check`, `npx --no-install tsc --noEmit -p src/service-worker/tsconfig.json`, Ruff check/format, Node syntax check, and Prettier check exited 0. `PYTHON=/home/runner/workspace/.pythonlibs/bin/python node tests/mcp_browser_e2e.mjs` exited 0 (15 browser assertions). The Chromium test used the actual production preview and isolated backend, covering missing/insufficient-scope rejection, idempotent event ingestion, admin snapshot/stream, UI interaction, backend restart, and persistence of the scoped API key and session. Tests used frozen project dependencies and temporary SQLite data. The existing `/tmp` permissions caused 7 security tests to fail on the first attempt; rerunning under a private mode-0700 TMPDIR passed without changing tests or gates.

`npm run build:clean` exits 1: the ELK worker is 1596.6 kB against the unchanged 900 kB frontend chunk limit. The Docker image build now invokes the same clean production build gate, so it fails closed until that budget passes. A push to the authorized feature branch triggers only the Batch F and ELK qualification workflows; Docker, PyPI, and release publishing workflows target `main` or `release`. Local restart/recovery was verified, but no production deployment, rollback drill, or deployment smoke test was run. Release readiness remains 60/100 and ELK remains 40/100.

## Exact-SHA CI for source commit `8d6bfd5757041fad5ed530ced3fd228a10439b67`
| Workflow run | Result |
|---|---|
| Batch F `51902523055` | Backend-independent passed, including the new authenticated Streamable HTTP tests. Frontend install and audit passed; production application check failed only at the unchanged ELK chunk budget. Bundle evidence uploaded. |
| ELK source build `51902523081` | Compile and all 43 upstream tests passed; all 12 algorithm layouts/metadata and 32 MrTree geometry cases passed. Size check failed: 1,550,945-byte optimized worker exceeds the 921,600-byte cap by 629,345 bytes. |

The ELK run uploaded GWT attribution artifact `17894293288` (2,232,280 bytes; SHA-256 `7df13afaee97cb07a1d5e4b062887e9cfeefc54df1eba52e3390ecbe351da54b`). Its largest initial split packages were `org.eclipse.emf.ecore.impl` 163,544 bytes (10.4%), `com.google.gwt.lang` 101,496 (6.4%), `org.eclipse.elk.alg.layered.intermediate` 101,220 (6.4%), `com.google.common.collect` 69,561 (4.4%), and `org.eclipse.emf.ecore.util` 61,066 (3.9%). A copy is retained in the ignored qualification lab. The report-only update to this status is a separate commit; no application or test source changed after the CI-tested source commit.
