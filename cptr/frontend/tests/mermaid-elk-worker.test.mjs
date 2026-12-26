import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const read = (path) => readFile(new URL(path, import.meta.url), 'utf8');

test('Mermaid keeps its lazy full-featured renderer and strict SVG security', async () => {
	const source = await read('../src/lib/components/markdown/MermaidBlock.svelte');
	assert.match(source, /import\('mermaid'\)/);
	assert.match(source, /securityLevel:\s*'strict'/);
	assert.match(source, /mermaid\.render\(/);
});

test('ELK uses the upstream worker API instead of a monolithic client chunk', async () => {
	const config = await read('../vite.config.ts');
	const shim = await read('../src/lib/vendor/elk-web-worker.ts');
	assert.match(config, /find: \/\^elkjs\\\/lib\\\/elk\\\.bundled\\\.js\$\//);
	assert.match(config, /elk-web-worker\.ts/);
	assert.match(shim, /from 'elkjs\/lib\/elk-api\.js'/);
	assert.match(shim, /from 'elkjs\/lib\/elk-worker\.min\.js\?url'/);
	assert.match(shim, /extends ELK/);
	assert.match(shim, /super\(\{ \.\.\.options, workerUrl \}\)/);
	assert.doesNotMatch(shim, /fallback|stub|unavailable/);
});
