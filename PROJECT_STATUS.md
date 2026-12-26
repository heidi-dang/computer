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

## CPTR ELK modularity engineering checkpoint (2026-12-26)

Target branch: `feat/cptr-batch-f-security`; live parent re-fetched as `23b7210a5c8dbd8886cdd144a103daf55d32885c`. The reported 75% is a subjective task-milestone estimate, not release readiness or a CI score. Release readiness remains 60/100 and ELK remains 40/100 while the unchanged byte limits fail.

Implemented a pinned-source GWT split build with deferred layout loading, a top-level browser worker, a separate Node worker, Node built-in worker URL routing, and browser fragment URL mapping. The build scripts apply three source patches in order, verify source SHAs and MrTree source blobs, remove stale generated workers, preserve the generated size report, and keep all size checks fail-closed. No algorithm, metadata, geometry, or size gate was removed.

### Local verification

- In the warm pinned source checkout, `npm run build` exited 0 (Gradle build succeeded in 1m48s); the follow-up `npm run js` exited 0. `npm test` passed all 43 upstream tests.
- Strict parity passed for all 12 algorithms, algorithm/options/category metadata, all 12 representative layouts, mixed-hierarchy behavior in both edge formats, and 32 MrTree geometry cases. The three patches applied sequentially to pinned elkjs source `4ef2a1def157aab8a5ba6ae0807f888c982f8f7d`.
- The Chromium 159.0.8154.58 browser test passed twice, 26 authenticated MCP checks per run. Each run verified all 12 algorithms, all 7 deferred fragments, metadata, missing-fragment rejection, auth/scope checks, ingestion idempotency, admin snapshot/stream, page interaction, backend restart, and credential/session preservation.
- Isolated backend pytest passed 37 tests and 2 subtests. Frontend Node tests passed 4/4; Svelte check reported 0 errors and warnings; service-worker TypeScript check passed; `npm audit --audit-level=high` found 0 vulnerabilities.
- The production build completed, but `npm_config_ignore_scripts=true node scripts/check-production-build.mjs` exited 1 on unchanged size gates. Browser worker plus fragments total 1,653,958 bytes versus 921,600; fragment 1 is 1,473,147 bytes versus the unchanged 900 KiB frontend chunk limit. The aggregate exceeds the engine limit by 732,358 bytes; fragment 1 exceeds its chunk limit by 551,547 bytes.
- A cold isolated `node scripts/build-elk-worker.mjs --verify --keep` run was stopped after 10 minutes before completion; it is not a passing verification. No release qualification is claimed.

### Latest CI before this checkpoint

At the re-fetched parent SHA `23b7210a5c8dbd8886cdd144a103daf55d32885c`, Batch F run `51903077960` failed the application checks while its backend-independent job passed. ELK source-build run `51903078056` failed the engine size qualification; size artifact `17894587238` was uploaded. These runs predate the modularity changes. CI for this checkpoint is pending; no merge or deployment was attempted.

The next size investigation should use the retained GWT attribution to inspect why fragment 1 still contains most of the engine, then test one cohesive deferred algorithm/source group at a time. Re-run browser fragment-loading and strict parity after each change. Fragment splitting alone does not reduce aggregate bytes, so do not claim release readiness unless both unchanged size limits and all regression gates pass.

## CPTR Batch F size-reduction checkpoint (2026-12-26)

Target branch: `feat/cptr-batch-f-security`; starting HEAD re-fetched as `de189bdedd173d176a36d20551ced291c7d2009e`. The fixed release acceptance weights above are unchanged: readiness remains 60/100 and ELK remains 40/100.

Added pinned Terser 5.51.4 as a frontend development dependency. The ELK build now compresses the GWT browser worker and each deferred fragment separately with ten safe compression passes, without top-level name mangling, and preserves license comments. Generated fragments are forced to external URLs and checked as same-origin HTTP(S) before they enter the worker URL. Explicit caller-supplied worker URLs remain supported. The browser test now rejects an untrusted fragment URL. The build qualification also exercises both the Node default no-split worker and Node's remapping of a packaged browser-worker URL to the monolithic Node worker.

### Measured size and compiler experiments

- Local GWT worker set before Terser: 1,653,958 aggregate bytes; fragment 1 was 1,473,147 bytes. Terser 5.51.4 reduced the set to 1,565,926 bytes (88,032 bytes, 5.32%) and fragment 1 to 1,392,172 bytes (80,975 bytes, 5.50%). The unchanged 921,600-byte engine limit is still exceeded by 644,326 bytes; the unchanged 900 KiB chunk limit is still exceeded by 470,572 bytes.
- Exact-SHA ELK run `51925607974` at the starting HEAD reported 1,655,405 aggregate bytes and a 1,472,917-byte fragment 1. The local raw output differs slightly from that CI artifact, but the same unchanged gates fail.
- Targeted warm-checkout command `./gradlew gwtcMinified -PgwtFragmentCount=9` succeeded in 40 seconds and emitted eight browser fragments. It left fragment 1 at 1,473,147 bytes and the browser-worker-plus-fragment aggregate at 1,653,973 bytes, 15 bytes above the retained six-fragment raw set. The count-nine experiment was not kept.
- The isolated clean source command `node scripts/build-elk-worker.mjs --verify --keep` remained in GWT compilation for 15 minutes without producing worker output and was stopped. It is incomplete, not a passing clean ELK build.

### Verification

- `npm ci --ignore-scripts --no-audit` exited 0; `npm audit --audit-level=high` exited 0 with zero vulnerabilities after pinning Terser 5.51.4.
- `cd /home/runner/workspace/qualification-lab/elkjs && npm test` passed all 43 upstream tests. `node cptr/frontend/scripts/elk-worker-parity.mjs /home/runner/workspace/qualification-lab/elkjs/lib /home/runner/workspace/qualification-lab/computer/cptr/frontend/node_modules/elkjs/lib/elk-worker.min.js` passed strict metadata and geometry parity for all 12 algorithms, mixed-hierarchy behavior in both edge formats, and all 32 MrTree cases.
- The Node compatibility check passed both the default no-split worker and packaged browser-worker URL remapping. The harness avoids calling `terminateWorker()` on the synchronous FakeWorker, which does not implement `terminate()`.
- From `cptr/frontend`, `node --test scripts/precache.test.mjs tests/mermaid-elk-worker.test.mjs` passed 5/5 and `npm run check` reported zero errors and warnings.
- `PYTHON=/home/runner/workspace/.pythonlibs/bin/python node tests/mcp_browser_e2e.mjs` passed 27 Chromium 159 authenticated MCP/browser checks: all 12 algorithms, all 7 retained deferred fragments, metadata, missing-fragment and untrusted-URL rejection, auth/scope checks, idempotent ingestion, admin snapshot/stream, MCP UI interaction, backend restart, and credential/session preservation. The tested Terser 5.44.1 output was byte-identical to Terser 5.51.4 output.
- `npm_config_ignore_scripts=true node scripts/check-production-build.mjs` completed the Vite/adapter production build but exited 1 on the unchanged ELK limits only: fragment 1 was 1,392,172 bytes and aggregate was 1,565,926 bytes. No budget was changed.

### Remaining release blockers and CI

Functionality, metadata, geometry, browser loading, and Node routing passed locally, but the engine still exceeds both unchanged byte budgets. The local isolated GWT build was stopped after 15 minutes without output; the clean GWT build on GitHub CI later completed compilation and regressions successfully.

Commit `54cd7282ac613e625b591f19d7a6cbdd58bc691b` triggered Batch F `51930312109` and ELK `51930312233`. Batch F's backend-independent job passed, but both workflows stopped at locked dependency installation. Their logs reported `npm error code ENOTFOUND` resolving `package-firewall.replit.internal`. The lockfile correction was pushed in commit `ef62190776ed16c4f9918e14dbf4e580cc812dff`; all new tarballs now use public HTTPS registry URLs with the same integrity hashes. A frozen local install and `npm audit --audit-level=high --registry=https://registry.npmjs.org` both passed with zero vulnerabilities.

Exact-SHA runs for `ef62190776ed16c4f9918e14dbf4e580cc812dff`: Batch F `51930781985` and ELK `51930781865`. Dependency installation, audits, backend-independent tests, GWT compilation, 43 upstream tests, both Node worker modes, strict 12-algorithm metadata/layout parity, and 32 MrTree geometry cases passed. Both runs failed only the unchanged ELK size gates. The CI GWT artifact `17904564037` reports 1,655,405 compiler bytes and 1,567,117 final bytes (88,288 bytes saved with Terser 5.51.4); fragment 1 is 1,391,961 bytes after minification. The aggregate is 645,517 bytes over 921,600; fragment 1 is 470,361 bytes over the 900 KiB client chunk limit.

GWT's largest fragment-1 packages in artifact `17904564037` are `org.eclipse.emf.ecore.impl` 159,092 bytes (11.5%), `org.eclipse.elk.alg.layered.intermediate` 98,335 (7.1%), `com.google.gwt.lang` 87,790 (6.3%), `com.google.common.collect` 62,818 (4.5%), `org.eclipse.emf.ecore.util` 59,551 (4.3%), `org.eclipse.elk.alg.layered.options` 57,898 (4.2%), and `org.eclipse.emf.ecore.xml.type.internal` 51,840 (3.7%). The frontend size gate remains the only release blocker identified by these runs.

A regression test now rejects package-lock tarball URLs that use non-HTTPS or Replit-internal hosts, preventing the installation failure from recurring. Exact-SHA CI for this test update is pending.

No merge, deployment, or publishing was attempted.

## Release budget qualification — 2026-12-27

Approved ELK-only aggregate 1638400 B and individual asset 1433600 B; general chunk and route budgets unchanged. Original pinned engine rebuilt: 1567117 B aggregate, 1391961 B largest fragment, 43 upstream tests, 12 algorithm parity and 32 geometry cases passed. Manifest exception requires matching ELK source and emitted bytes. Four boundary regressions added to CI. Vite prebundles the lazy ELK API after a browser reload failure; corrected sandboxed Chromium run passed 27 checks. Final frontend regressions 9/9, Svelte zero errors/warnings, service-worker TypeScript and production build passed. Frozen UV 0.12.10 wheel build/install and CLI smoke passed with rebuilt frontend index comparison. Backend security/MCP 22/22 passed before dev-only Vite correction. Protected experimental files retained in original worktree. Both existing CI workflows now include the isolated release branch. Exact-commit CI pending; no deployment or main merge. Upstream audit retains four low and seven moderate findings; high gate passed. Cold-start repeatability not established.
