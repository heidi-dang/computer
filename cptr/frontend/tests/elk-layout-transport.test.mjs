import test from 'node:test';
import assert from 'node:assert/strict';
import { project, restore } from '../src/lib/vendor/elk-layout-transport.ts';

test('layout transport preserves renderer references without cloning them', () => {
	const fn = () => 1;
	const graph = {
		id: 'root',
		children: [{ id: 'a', width: 5, domId: { fn }, calcIntersect: fn }],
		edges: [{ id: 'e', sources: ['a'], targets: ['a'], edgeData: { fn } }]
	};
	const payload = project(graph);
	assert.doesNotThrow(() => structuredClone(payload));
	assert.equal(payload.children[0].domId, undefined);
	const result = restore(graph, { ...payload, children: [{ ...payload.children[0], x: 12 }] });
	assert.equal(result.children[0].calcIntersect, fn);
	assert.equal(result.children[0].domId, graph.children[0].domId);
	assert.equal(result.children[0].x, 12);
	assert.equal(result.edges[0].edgeData.fn, fn);
});
test('nested children are restored by identity rather than order', () => {
	const graph = {
		id: 'root',
		children: [
			{
				id: 'group',
				children: [
					{ id: 'a', domId: () => 1 },
					{ id: 'b', domId: () => 2 }
				]
			}
		]
	};
	const payload = project(graph);
	payload.children[0].children.reverse();
	const result = restore(graph, payload);
	assert.equal(result.children[0].children[0].domId(), 2);
	assert.equal(result.children[0].children[1].domId(), 1);
});
