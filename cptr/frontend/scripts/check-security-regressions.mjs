import assert from 'node:assert/strict';
import { test } from 'node:test';
import katex from 'katex';
import parser from 'postcss-selector-parser';
import mermaid from 'mermaid';
test('KaTeX renders mathematics', () => assert.match(katex.renderToString('x^2'), /katex/));
test('KaTeX rejects untrusted javascript link', () =>
	assert.ok(
		!katex
			.renderToString('\\href{javascript:alert(1)}{x}', { trust: false, throwOnError: false })
			.includes('href="javascript:')
	));
test('selector parser preserves typography selector', () =>
	assert.equal(parser().processSync('.prose :where(p)'), '.prose :where(p)'));
test('Mermaid parses flowchart', async () => assert.ok(await mermaid.parse('graph TD; A-->B')));
