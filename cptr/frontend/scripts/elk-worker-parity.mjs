import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const [candidateLibrary, referenceWorker] = process.argv.slice(2);
if (!candidateLibrary || !referenceWorker) {
	throw new Error(
		'Usage: node elk-worker-parity.mjs <candidate-lib-directory> <reference-worker.js>'
	);
}

const candidateDir = path.resolve(candidateLibrary);
const candidateRequire = createRequire(path.join(candidateDir, 'elk-api.js'));
const ELK = candidateRequire('./elk-api.js');
const Worker = candidateRequire('web-worker');
// Node worker_threads cannot load the browser GWT split fragments. Use the
// monolithic Node worker for strict API parity; Chromium exercises browser
// fragment loading, missing-fragment failures, and all algorithms separately.
const candidateWorker = path.join(candidateDir, 'elk-worker-node.min.js');
const referenceWorkerPath = path.resolve(referenceWorker);
const reference = new ELK({ workerFactory: () => new Worker(referenceWorkerPath) });
const candidate = new ELK({ workerFactory: () => new Worker(candidateWorker) });

function parityGraph(algorithm) {
	return {
		id: 'root',
		layoutOptions: { 'elk.algorithm': algorithm, 'elk.randomSeed': '1' },
		children: [
			{ id: 'a', width: 30, height: 20 },
			{ id: 'b', width: 40, height: 30 }
		],
		edges: [{ id: 'e', sources: ['a'], targets: ['b'] }]
	};
}

function mrtreeGraph(direction, textureLength, spacing) {
	return {
		id: 'root',
		layoutOptions: {
			'elk.algorithm': 'mrtree',
			'elk.direction': direction,
			'elk.randomSeed': '1',
			'elk.spacing.nodeNode': String(spacing),
			'elk.mrtree.edgeEndTextureLength': String(textureLength),
			'elk.mrtree.edgeRoutingMode': 'AVOID_OVERLAP'
		},
		children: [
			{ id: 'a', width: 30, height: 20 },
			{ id: 'b', width: 40, height: 30 },
			{ id: 'c', width: 70, height: 15 },
			{ id: 'd', width: 20, height: 50 }
		],
		edges: [
			{ id: 'ab', sources: ['a'], targets: ['b'] },
			{ id: 'ac', sources: ['a'], targets: ['c'] },
			{ id: 'bd', sources: ['b'], targets: ['d'] }
		]
	};
}

function mixedHierarchyGraph(primitiveEdgeFormat) {
	const edge = primitiveEdgeFormat
		? { id: 'a1:0', source: 'a1', target: 'A' }
		: { id: 'a1:0', sources: ['a1'], targets: ['A'] };
	return {
		id: 'root',
		children: [
			{
				id: 'A',
				children: [{ id: 'a1' }, { id: 'a2' }, { id: '$generated_A_initial_0' }],
				edges: [edge]
			},
			{ id: '$generated_root_initial_0' }
		]
	};
}

try {
	const algorithms = await reference.knownLayoutAlgorithms();
	assert.equal(algorithms.length, 12, 'the reference must expose all 12 algorithms');
	assert.deepStrictEqual(await candidate.knownLayoutAlgorithms(), algorithms, 'algorithm metadata');
	assert.deepStrictEqual(
		await candidate.knownLayoutOptions(),
		await reference.knownLayoutOptions(),
		'option metadata'
	);
	assert.deepStrictEqual(
		await candidate.knownLayoutCategories(),
		await reference.knownLayoutCategories(),
		'category metadata'
	);
	console.log('Strict metadata parity: 12 algorithms, options, and categories');

	for (const { id } of algorithms) {
		const graph = parityGraph(id);
		assert.deepStrictEqual(
			await candidate.layout(structuredClone(graph)),
			await reference.layout(structuredClone(graph)),
			`layout parity for ${id}`
		);
	}
	console.log('Strict layout parity: 12 algorithms');

	for (const primitiveEdgeFormat of [false, true]) {
		const edgeFormat = primitiveEdgeFormat ? 'primitive' : 'structured';
		const graph = mixedHierarchyGraph(primitiveEdgeFormat);
		const includeOptions = {
			layoutOptions: {
				'elk.algorithm': 'org.eclipse.elk.layered',
				'elk.hierarchyHandling': 'INCLUDE_CHILDREN'
			}
		};
		const actual = await candidate.layout(structuredClone(graph), structuredClone(includeOptions));
		const expected = await reference.layout(
			structuredClone(graph),
			structuredClone(includeOptions)
		);
		assert.deepStrictEqual(actual, expected, `${edgeFormat} mixed-hierarchy geometry`);
		const sections = actual.children[0].edges[0].sections;
		assert.equal(sections.length, 1, `${edgeFormat} hierarchy-crossing edge section count`);
		assert.ok(
			sections[0].startPoint && sections[0].endPoint,
			`${edgeFormat} hierarchy-crossing edge endpoints`
		);

		const separateOptions = {
			layoutOptions: {
				'elk.algorithm': 'org.eclipse.elk.layered',
				'elk.hierarchyHandling': 'SEPARATE_CHILDREN'
			}
		};
		let candidateFailure;
		let referenceFailure;
		try {
			await candidate.layout(structuredClone(graph), structuredClone(separateOptions));
		} catch (error) {
			candidateFailure = error;
		}
		try {
			await reference.layout(structuredClone(graph), structuredClone(separateOptions));
		} catch (error) {
			referenceFailure = error;
		}
		assert.match(candidateFailure?.message ?? '', /UnsupportedGraphException/);
		assert.match(referenceFailure?.message ?? '', /UnsupportedGraphException/);
		assert.equal(
			candidateFailure.message,
			referenceFailure.message,
			`${edgeFormat} separate-children rejection parity`
		);
	}
	console.log(
		'Strict mixed-hierarchy parity: nested edge layout and rejection in both edge formats'
	);

	let geometryCases = 0;
	for (const direction of ['DOWN', 'UP', 'LEFT', 'RIGHT']) {
		for (const textureLength of [0, 7, 20, 100]) {
			for (const spacing of [5, 50]) {
				const graph = mrtreeGraph(direction, textureLength, spacing);
				assert.deepStrictEqual(
					await candidate.layout(structuredClone(graph)),
					await reference.layout(structuredClone(graph)),
					`MrTree geometry parity for ${direction}/${textureLength}/${spacing}`
				);
				geometryCases += 1;
			}
		}
	}
	assert.equal(geometryCases, 32);
	console.log(`Strict MrTree edge-end geometry parity: ${geometryCases} cases`);
} finally {
	reference.terminateWorker();
	candidate.terminateWorker();
}
