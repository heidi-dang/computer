import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
	mkdtempSync,
	mkdirSync,
	writeFileSync,
	copyFileSync,
	rmSync,
	readFileSync,
	existsSync
} from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const checker = fileURLToPath(new URL('./check-production-build.mjs', import.meta.url));
function fixture(sizes, ordinary = 1) {
	const root = mkdtempSync(path.join(tmpdir(), 'cptr-budget-test-'));
	try {
		const put = (name, data, mode) => {
			const p = path.join(root, name);
			mkdirSync(path.dirname(p), { recursive: true });
			writeFileSync(p, data, { mode });
		};
		put('scripts/check-production-build.mjs', '');
		copyFileSync(checker, path.join(root, 'scripts/check-production-build.mjs'));
		copyFileSync(
			fileURLToPath(new URL('./check-elk-distribution.mjs', import.meta.url)),
			path.join(root, 'scripts/check-elk-distribution.mjs')
		);
		put('bin/npm', '#!/bin/sh\nexit 0\n', 0o755);
		const client = '.svelte-kit/output/client/';
		const manifest = {};
		for (const [i, source] of [
			'src/routes/+layout.svelte',
			'src/routes/mcp/+page.svelte',
			'src/routes/+page.svelte'
		].entries()) {
			const file = 'route' + i + '.js';
			manifest[source] = { file, isEntry: true };
			put(client + file, Buffer.alloc(1));
		}
		manifest['ordinary'] = { file: 'ordinary.js' };
		put(client + 'ordinary.js', Buffer.alloc(ordinary));
		put(client + '.vite/manifest.json', JSON.stringify(manifest));
		const files = [...sizes.slice(0, 2), sizes[2], 1, 1, 1, 1, 1].map((outputBytes, i) => ({
			file: i === 0 ? 'elk-worker.min.js' : 'elk-worker-fragment-' + i + '.min.js',
			outputBytes
		}));
		for (const item of files) {
			const source = 'src/lib/vendor/elk-worker-chunks/' + item.file;
			const file = '_app/immutable/assets/' + item.file;
			put(source, Buffer.alloc(item.outputBytes));
			put('build/' + item.file.replace('.min.js', '.min.hash.js'), Buffer.alloc(item.outputBytes));
			put(client + file, Buffer.alloc(item.outputBytes));
			manifest[source] = { file, src: source };
		}
		put(client + '.vite/manifest.json', JSON.stringify(manifest));
		put(
			'.cache/elk-worker-size-report.json',
			JSON.stringify({ files, finalAggregateBytes: files.reduce((a, b) => a + b.outputBytes, 0) })
		);
		return spawnSync(process.execPath, [path.join(root, 'scripts/check-production-build.mjs')], {
			encoding: 'utf8',
			env: { ...process.env, PATH: path.join(root, 'bin') + path.delimiter + process.env.PATH }
		});
	} finally {
		rmSync(root, { recursive: true, force: true });
	}
}
test('approved ELK limits inclusive', () => {
	assert.equal(fixture([1433600, 204794, 1]).status, 0);
});
test('ELK asset one byte over fails', () => {
	const r = fixture([1433601, 1, 1]);
	assert.equal(r.status, 1);
	assert.match(r.stderr, /exceeds ELK asset limit/);
});
test('ELK aggregate one byte over fails', () => {
	const r = fixture([1433600, 204795, 1]);
	assert.equal(r.status, 1);
	assert.match(r.stderr, /exceeds the approved ELK engine limit/);
});
test('ordinary chunk limit remains unchanged', () => {
	const r = fixture([1, 1, 1], 921601);
	assert.equal(r.status, 1);
	assert.match(r.stderr, /exceeds client chunk limit/);
});
test('public clean build generates verified ELK before checking production output', () => {
	const { scripts } = JSON.parse(readFileSync(new URL('../package.json', import.meta.url)));
	const npm = process.platform === 'win32' ? 'npm.cmd' : 'npm';
	for (const fail of [false, true]) {
		const root = mkdtempSync(path.join(tmpdir(), 'cptr-clean-build-entry-'));
		try {
			mkdirSync(path.join(root, 'scripts'));
			writeFileSync(
				path.join(root, 'package.json'),
				JSON.stringify({
					name: 'clean-build-entry-fixture',
					scripts: { 'build:clean': scripts['build:clean'], 'build:elk': scripts['build:elk'] }
				})
			);
			writeFileSync(
				path.join(root, 'scripts/build-elk-worker.mjs'),
				"import { writeFileSync } from 'node:fs'; if (!process.argv.includes('--verify')) process.exit(43); " +
					(fail ? 'process.exit(42);' : "writeFileSync('elk-generated', 'verified');")
			);
			writeFileSync(
				path.join(root, 'scripts/check-production-build.mjs'),
				"import { existsSync, writeFileSync } from 'node:fs'; if (!existsSync('elk-generated')) process.exit(44); writeFileSync('checked', 'yes');"
			);
			const result = spawnSync(npm, ['run', 'build:clean'], {
				cwd: root,
				encoding: 'utf8',
				timeout: 10000
			});
			assert.equal(result.status, fail ? 42 : 0, result.stderr);
			assert.equal(existsSync(path.join(root, 'checked')), !fail);
		} finally {
			rmSync(root, { recursive: true, force: true });
		}
	}
});
