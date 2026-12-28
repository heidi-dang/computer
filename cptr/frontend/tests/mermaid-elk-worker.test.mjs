import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const read = (/** @type {string} */ path) => readFile(new URL(path, import.meta.url), 'utf8');

test('Mermaid keeps its lazy full-featured renderer and strict SVG security', async () => {
	const source = await read('../src/lib/components/markdown/MermaidBlock.svelte');
	assert.match(source, /import\('mermaid'\)/);
	assert.match(source, /securityLevel:\s*'strict'/);
	assert.match(source, /mermaid\.render\(/);
});

test('ELK uses the upstream worker API and maps every deferred fragment', async () => {
	const config = await read('../vite.config.ts');
	const shim = await read('../src/lib/vendor/elk-web-worker.ts');
	assert.match(config, /find: \/\^elkjs\\\/lib\\\/elk\\\.bundled\\\.js\$\//);
	assert.match(config, /elk-web-worker\.ts/);
	assert.match(shim, /from 'elkjs\/lib\/elk-api\.js'/);
	assert.match(shim, /new URL\('\.\/elk-worker-chunks\/elk-worker\.min\.js', import\.meta\.url\)/);
	assert.match(shim, /extends ELK/);
	assert.match(shim, /import\.meta\.glob\(/);
	assert.match(shim, /query:\s*'\?url&no-inline'/);
	assert.match(shim, /elk-worker-fragment-\*\.min\.js/);
	assert.match(shim, /searchParams\.set\(`__gwtFragment\$\{id\}`/);
	assert.match(shim, /sort\(\(left, right\) => left\.id - right\.id\)/);
	assert.match(shim, /new Worker\(workerUrl\)/);
	assert.match(shim, /options\.workerFactory \?\?/);
	assert.match(shim, /resolveTrustedWorkerUrl/);
	assert.match(shim, /resolved\.origin !== base\.origin/);
	assert.match(shim, /same-origin HTTP\(S\) URL/);
	assert.doesNotMatch(shim, /fallback|stub|unavailable/);
});

test('ELK can exercise a deliberately broken deferred-fragment URL', async () => {
	const shim = await read('../src/lib/vendor/elk-web-worker.ts');
	assert.match(shim, /export const elkWorkerFragmentAssets/);
	assert.match(shim, /fragments: Record<string, string>/);
	assert.match(shim, /export function createElkWorker/);
});

test('frontend lockfile does not depend on an internal package registry', async () => {
	const lockfile = JSON.parse(await read('../package-lock.json'));
	for (const [name, entry] of Object.entries(lockfile.packages ?? {})) {
		if (typeof entry.resolved !== 'string') continue;
		const resolved = new URL(entry.resolved);
		assert.equal(resolved.protocol, 'https:', `${name} must resolve over HTTPS`);
		assert.doesNotMatch(
			resolved.hostname,
			/\.replit\.internal$/i,
			`${name} must not depend on a Replit-internal registry`
		);
	}
});
