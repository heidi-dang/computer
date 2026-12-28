import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const root = new URL('../src/', import.meta.url);
const cptrRoot = new URL('../../', import.meta.url);
const read = (/** @type {string} */ path) => readFile(new URL(path, root), 'utf8');
const readCptr = (/** @type {string} */ path) => readFile(new URL(path, cptrRoot), 'utf8');

test('chat models expose source and agent metadata needed for grouping', async () => {
	const store = await read('lib/stores/chat.ts');
	const backend = await readCptr('routers/chat.py');
	assert.match(store, /source_name\?:\s*string/);
	assert.match(store, /agent_id\?:\s*string/);
	assert.match(store, /profile_id\?:\s*string/);
	assert.match(backend, /"source_name":\s*conn\.get\("name"\)/);
});

test('model selector groups rows by provider or agent and searches source metadata', async () => {
	const selector = await read('lib/components/common/ModelSelector.svelte');
	assert.match(selector, /sourceLabel\(/);
	assert.match(selector, /displayModelName\(/);
	assert.match(selector, /modelSearchText\(/);
	assert.match(selector, /source_name/);
	assert.match(selector, /agent_id/);
	assert.match(selector, /profile_id/);
	assert.match(selector, /section:/);
});

test('model picker keeps full names readable and gives mobile substantially more space', async () => {
	const selector = await read('lib/components/common/ModelSelector.svelte');
	const dropdown = await read('lib/components/DropdownMenu.svelte');

	assert.match(selector, /wrapLabel:\s*true/);
	assert.match(selector, /min\(24rem,calc\(100vw-1rem\)\)/);
	assert.match(selector, /min\(58dvh,30rem\)/);
	assert.match(dropdown, /section\?:\s*string/);
	assert.match(dropdown, /wrapLabel\?:\s*boolean/);
	assert.match(dropdown, /whitespace-normal/);
	assert.match(dropdown, /break-words/);
});
