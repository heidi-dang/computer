export function precachePaths(entries: readonly (string | { path: string })[]): string[] {
	return [...new Set(entries.map((entry) => typeof entry === 'string' ? entry : entry.path))]
		.filter((path) => !path.includes('sql-wasm.wasm'));
}
