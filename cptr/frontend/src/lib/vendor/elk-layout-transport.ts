// ELK receives only layout schema fields. Mermaid renderer metadata stays local.
const fields = new Set([
	'id',
	'x',
	'y',
	'width',
	'height',
	'layoutOptions',
	'properties',
	'children',
	'ports',
	'labels',
	'edges',
	'text',
	'sources',
	'targets',
	'source',
	'target',
	'sourcePort',
	'targetPort',
	'sourcePoint',
	'targetPoint',
	'sections',
	'startPoint',
	'endPoint',
	'bendPoints',
	'junctionPoints',
	'incomingShape',
	'outgoingShape',
	'incomingSections',
	'outgoingSections',
	'container'
]);
const collections = ['children', 'ports', 'labels', 'edges', 'sections'] as const;

export function project<T>(graph: T): T {
	const result: Record<string, unknown> = {};
	for (const [key, value] of Object.entries(graph as object)) {
		if (!fields.has(key)) continue;
		result[key] =
			collections.some((name) => name === key) && Array.isArray(value)
				? value.map(project)
				: structuredClone(value);
	}
	return result as T;
}

export function restore<T, R>(original: T, output: R): R {
	const source = original as Record<string, unknown>;
	const result = { ...source, ...output } as Record<string, unknown>;
	for (const key of collections) {
		const before = source[key];
		const after = (output as Record<string, unknown>)[key];
		if (!Array.isArray(before) || !Array.isArray(after)) continue;
		result[key] = after.map((item, index) => {
			const prior =
				item.id === undefined ? before[index] : before.find((entry) => entry.id === item.id);
			return prior === undefined ? item : restore(prior, item);
		});
	}
	return result as R;
}
