import ELK from 'elkjs/lib/elk-api.js';
const workerUrl = new URL('./elk-worker-chunks/elk-worker.min.js', import.meta.url).href;

export const elkWorkerFragmentAssets = import.meta.glob(
	'./elk-worker-chunks/elk-worker-fragment-*.min.js',
	{
		eager: true,
		query: '?url',
		import: 'default'
	}
) as Record<string, string>;

export function createElkWorker(
	url: string,
	fragments: Record<string, string> = elkWorkerFragmentAssets
): Worker {
	const workerUrl = new URL(url, import.meta.url);
	const orderedFragments = Object.entries(fragments)
		.map(([path, assetUrl]) => {
			const match = path.match(/elk-worker-fragment-(\d+)\.min\.js$/);
			if (!match) throw new Error(`Invalid ELK fragment asset path: ${path}`);
			return { id: Number(match[1]), assetUrl };
		})
		.sort((left, right) => left.id - right.id);

	for (const { id, assetUrl } of orderedFragments) {
		workerUrl.searchParams.set(`__gwtFragment${id}`, assetUrl);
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
			workerFactory:
				options.workerFactory ??
				((url) => createElkWorker(url ?? resolvedWorkerUrl))
		});
	}
}
