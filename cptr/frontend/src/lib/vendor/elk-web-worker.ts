import ELK from 'elkjs/lib/elk-api.js';
const workerUrl = new URL('./elk-worker-chunks/elk-worker.min.js', import.meta.url).href;

export const elkWorkerFragmentAssets = import.meta.glob(
	'./elk-worker-chunks/elk-worker-fragment-*.min.js',
	{
		eager: true,
		query: '?url&no-inline',
		import: 'default'
	}
) as Record<string, string>;

function resolveTrustedWorkerUrl(value: string, base: URL, description: string): URL {
	const resolved = new URL(value, base);
	if (
		(resolved.protocol !== 'http:' && resolved.protocol !== 'https:') ||
		resolved.origin !== base.origin ||
		resolved.username.length > 0 ||
		resolved.password.length > 0
	) {
		throw new Error(`ELK ${description} must be a same-origin HTTP(S) URL`);
	}
	return resolved;
}

export function createElkWorker(
	url: string,
	fragments: Record<string, string> = elkWorkerFragmentAssets
): Worker {
	const moduleUrl = new URL(import.meta.url);
	// Preserve explicit ELK workerUrl overrides; only generated fragments are
	// constrained to the same-origin Vite asset bundle.
	const workerUrl = new URL(url, moduleUrl);
	const fragmentIds = new Set<number>();
	const orderedFragments = Object.entries(fragments)
		.map(([path, assetUrl]) => {
			const match = path.match(/elk-worker-fragment-(\d+)\.min\.js$/);
			if (!match) throw new Error(`Invalid ELK fragment asset path: ${path}`);
			const id = Number(match[1]);
			if (!Number.isSafeInteger(id) || id < 1 || fragmentIds.has(id)) {
				throw new Error(`Invalid or duplicate ELK fragment id: ${match[1]}`);
			}
			fragmentIds.add(id);
			return {
				id,
				url: resolveTrustedWorkerUrl(assetUrl, moduleUrl, `fragment ${id} URL`)
			};
		})
		.sort((left, right) => left.id - right.id);

	for (const { id, url: fragmentUrl } of orderedFragments) {
		workerUrl.searchParams.set(`__gwtFragment${id}`, fragmentUrl.href);
	}

	return new Worker(workerUrl);
}

// Preserve Mermaid's ELK constructor/API and all algorithms while running
// the generated ELK engine in a lazily loaded, same-origin Web Worker.
// This avoids importing the monolithic GWT engine into the main JS graph.
export default class WorkerElk extends ELK {
	constructor(options: ConstructorParameters<typeof ELK>[0] = {}) {
		const resolvedWorkerUrl = options.workerUrl ?? workerUrl;
		super({
			...options,
			workerUrl: resolvedWorkerUrl,
			workerFactory: options.workerFactory ?? ((url) => createElkWorker(url ?? resolvedWorkerUrl))
		});
	}

	override async layout<T extends import('elkjs/lib/elk-api.js').ElkNode>(
		graph: T,
		args?: import('elkjs/lib/elk-api.js').ElkLayoutArguments
	) {
		const { project, restore } = await import('./elk-layout-transport');
		return restore(graph, await super.layout(project(graph), args));
	}
}
