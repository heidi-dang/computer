import ELK from 'elkjs/lib/elk-api.js';
import workerUrl from 'elkjs/lib/elk-worker.min.js?url';

// Preserve Mermaid's ELK constructor/API and all algorithms while running
// the generated ELK engine in a lazily loaded, same-origin Web Worker.
// This avoids importing the monolithic GWT engine into the main JS graph.
export default class WorkerElk extends ELK {
	constructor(options: ConstructorParameters<typeof ELK>[0] = {}) {
		super({ ...options, workerUrl });
	}
}
