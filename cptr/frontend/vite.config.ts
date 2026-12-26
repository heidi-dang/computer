import adapter from '@sveltejs/adapter-static';
import { sveltekit } from '@sveltejs/kit/vite';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig } from 'vite';
import { fileURLToPath } from 'node:url';

export default defineConfig({
	// Prebundle the lazy worker API before browser navigation to avoid optimizer reloads.
	optimizeDeps: { include: ["elkjs/lib/elk-api.js"] },
	// Mermaid's default ELK loader uses the monolithic bundled engine.
	// Redirect only that import to the API-plus-worker implementation.
	resolve: {
		alias: [{
			find: /^elkjs\/lib\/elk\.bundled\.js$/,
			replacement: fileURLToPath(new URL('./src/lib/vendor/elk-web-worker.ts', import.meta.url))
		}]
	},
	plugins: [sveltekit({
			adapter: adapter({ fallback: 'index.html' }),
			compilerOptions: {
				runes: ({ filename }) => (filename.split(/[/\\]/).includes('node_modules') ? undefined : true)
			},
			paths: { relative: false },
			serviceWorker: { register: false }
		}), tailwindcss()],
	build: {
		// Intentional lazy editor/parser chunks can exceed Vite's generic 500 kB warning.
		// `build:clean` enforces the same 900 kB ceiling for entries and deferred client chunks.
		chunkSizeWarningLimit: 900,
		rolldownOptions: {
			// A monolithic generated ELK engine cannot be split by Rolldown's
			// maxSize option. The worker adapter above keeps it off the main thread.
			checks: {
				pluginTimings: false
			}
		}
	},
	server: {
		proxy: {
			'/api': {
				target: 'http://localhost:9741',
				changeOrigin: true,
				ws: true
			},
			'/v1': {
				target: 'http://localhost:9741',
				changeOrigin: true
			},
			'/socket.io': {
				target: 'http://localhost:9741',
				changeOrigin: true,
				ws: true
			}
		}
	}
});
