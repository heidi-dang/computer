import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
const checker = fileURLToPath(new URL('./check-elk-distribution.mjs', import.meta.url));
for (const mode of ['valid', 'vite-naming', 'missing', 'duplicate', 'corrupt', 'oversized'])
	test(mode, () => {
		const cwd = mkdtempSync(path.join(tmpdir(), 'cptr-elk-fixture-'));
		for (const d of ['.cache', 'build', 'src/lib/vendor/elk-worker-chunks'])
			mkdirSync(path.join(cwd, d), { recursive: true });
		const files = [];
		for (let i = 0; i < 8; i++) {
			const stem = i === 0 ? 'elk-worker' : `elk-worker-fragment-${i}`;
			const file = stem + '.min.js';
			const data = Buffer.alloc(mode === 'oversized' && i === 0 ? 1433601 : 20, i);
			files.push({ file, outputBytes: data.length });
			writeFileSync(path.join(cwd, 'src/lib/vendor/elk-worker-chunks', file), data);
			if (!(mode === 'missing' && i === 0))
				writeFileSync(
					path.join(cwd, 'build', stem + (mode === 'vite-naming' ? '.min.hash.js' : '-hash.js')),
					mode === 'corrupt' && i === 0 ? Buffer.alloc(20, 99) : data
				);
			if (mode === 'duplicate' && i === 0)
				writeFileSync(path.join(cwd, 'build', stem + '-other.js'), data);
		}
		writeFileSync(
			path.join(cwd, '.cache/elk-worker-size-report.json'),
			JSON.stringify({ files, finalAggregateBytes: files.reduce((s, f) => s + f.outputBytes, 0) })
		);
		const r = spawnSync(process.execPath, [checker], { cwd, encoding: 'utf8' });
		assert.equal(r.status === 0, ['valid', 'vite-naming'].includes(mode), r.stderr);
	});
