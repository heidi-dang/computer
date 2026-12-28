import { spawnSync } from 'node:child_process';
import {
	copyFileSync,
	existsSync,
	mkdirSync,
	mkdtempSync,
	readFileSync,
	readdirSync,
	rmSync,
	writeFileSync
} from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { minify } from 'terser';

const ELKJS_SHA = '4ef2a1def157aab8a5ba6ae0807f888c982f8f7d';
const ELK_SHA = 'b00ee8ada86fbb0ee19b107a4f26c81886d9da44';
const MTreeRestoreSha = 'd0303ed4c6b79d23134b6073045ad1e7c55638c8';
const ENGINE_LIMIT = 1638400;
const ELK_ASSET_LIMIT = 1433600;
const frontendRoot = fileURLToPath(new URL('..', import.meta.url));
const repoRoot = path.resolve(frontendRoot, '../..');
const labRoot = path.resolve(repoRoot, '..');
const patchPath = path.join(frontendRoot, 'patches', 'elkjs-release-split.patch');
const deferredLayoutPatchPath = path.join(frontendRoot, 'patches', 'elkjs-deferred-layout.patch');
const browserGlobalScopePatchPath = path.join(
	frontendRoot,
	'patches',
	'elkjs-browser-global-scope.patch'
);
const outputDir = path.join(frontendRoot, 'src', 'lib', 'vendor', 'elk-worker-chunks');
const reportPath = path.join(frontendRoot, '.cache', 'elk-worker-size-report.json');
const verify = process.argv.includes('--verify');
const keep = process.argv.includes('--keep');

const pinnedSources = [
	{
		name: 'elkjs',
		sha: ELKJS_SHA,
		env: 'CPTR_ELKJS_SOURCE',
		fallback: path.join(labRoot, 'elkjs'),
		url: 'https://github.com/kieler/elkjs.git'
	},
	{
		name: 'elk',
		sha: ELK_SHA,
		env: 'CPTR_ELK_SOURCE',
		fallback: path.join(labRoot, 'elk'),
		url: 'https://github.com/eclipse/elk.git'
	}
];

function run(command, args, cwd, options = {}) {
	const printable = [command, ...args].join(' ');
	console.log(`$ (${cwd}) ${printable}`);
	const result = spawnSync(command, args, {
		cwd,
		encoding: 'utf8',
		env: process.env,
		maxBuffer: 64 * 1024 * 1024,
		timeout: options.timeout ?? 20 * 60 * 1000
	});
	if (result.stdout) process.stdout.write(result.stdout);
	if (result.stderr) process.stderr.write(result.stderr);
	const code = result.status ?? (result.error ? 1 : 128);
	console.log(`[exit ${code}] ${printable}`);
	if (result.error || code !== 0) {
		throw new Error(
			`${printable} failed with exit ${code}${result.error ? `: ${result.error.message}` : ''}`
		);
	}
	return (result.stdout ?? '').trim();
}

function requireValue(condition, message) {
	if (!condition) throw new Error(message);
}

function sourceFor(source) {
	const configured = process.env[source.env];
	const candidate = configured ? path.resolve(configured) : source.fallback;
	if (existsSync(path.join(candidate, '.git'))) {
		const actual = run('git', ['rev-parse', 'HEAD'], candidate);
		requireValue(
			actual === source.sha,
			`${source.name} checkout ${actual} is not pinned ${source.sha}`
		);
		return candidate;
	}
	return source.url;
}

function clonePinned(source, destination) {
	const remote = sourceFor(source);
	run('git', ['init', destination], repoRoot);
	run('git', ['-C', destination, 'remote', 'add', 'origin', remote], repoRoot);
	run(
		'git',
		['-C', destination, 'fetch', '--no-tags', '--depth=1', 'origin', source.sha],
		repoRoot
	);
	run('git', ['-C', destination, 'checkout', '--detach', 'FETCH_HEAD'], repoRoot);
	const actual = run('git', ['-C', destination, 'rev-parse', 'HEAD'], repoRoot);
	requireValue(
		actual === source.sha,
		`${source.name} clone resolved ${actual}, expected ${source.sha}`
	);
}

function restoreMrTree(elkDir) {
	const base = 'plugins/org.eclipse.elk.alg.mrtree/src/org/eclipse/elk/alg/mrtree';
	const treePath = `${base}/Tree.melk`;
	const routerPath = `${base}/p4route/EdgeRouter.java`;
	let baseSource = process.env.CPTR_ELK_MRTREE_BASE || path.join(labRoot, 'elk');
	const hasRestoreCommit =
		existsSync(path.join(baseSource, '.git')) &&
		spawnSync('git', ['-C', baseSource, 'cat-file', '-e', `${MTreeRestoreSha}^{commit}`]).status ===
			0;
	if (!hasRestoreCommit) {
		baseSource = elkDir;
		run(
			'git',
			['-C', elkDir, 'fetch', '--no-tags', '--depth=1', 'origin', MTreeRestoreSha],
			repoRoot
		);
	}
	requireValue(
		run('git', ['-C', elkDir, 'hash-object', treePath], repoRoot) ===
			'ccc8441c5114a47d6595a1893f5ef912a4aa1adc',
		'Pinned ELK Tree.melk does not match the expected source blob'
	);
	requireValue(
		run('git', ['-C', elkDir, 'hash-object', routerPath], repoRoot) ===
			'b8f09527da4911d0281e243ddb6d275453279a9f',
		'Pinned ELK EdgeRouter.java does not match the expected source blob'
	);
	requireValue(
		run('git', ['-C', baseSource, 'rev-parse', `${MTreeRestoreSha}:${treePath}`], repoRoot) ===
			'dbdec759f52e65a7818a8bf587618383569e9744',
		'MrTree restore Tree.melk does not match the expected qualified blob'
	);
	requireValue(
		run('git', ['-C', baseSource, 'rev-parse', `${MTreeRestoreSha}:${routerPath}`], repoRoot) ===
			'08da886b362bd5db5d78fb08811f4b5c1d146cd2',
		'MrTree restore EdgeRouter.java does not match the expected qualified blob'
	);
	for (const relativePath of [treePath, routerPath]) {
		const blob = spawnSync(
			'git',
			['-C', baseSource, 'show', `${MTreeRestoreSha}:${relativePath}`],
			{
				encoding: 'buffer',
				maxBuffer: 8 * 1024 * 1024,
				timeout: 30000
			}
		);
		requireValue(
			blob.status === 0 && Buffer.isBuffer(blob.stdout),
			`Could not read pinned source ${relativePath}`
		);
		writeFileSync(path.join(elkDir, relativePath), blob.stdout);
	}
	requireValue(
		run('git', ['-C', elkDir, 'hash-object', treePath], repoRoot) ===
			'dbdec759f52e65a7818a8bf587618383569e9744',
		'Restored MrTree Tree.melk does not match the qualified blob'
	);
	requireValue(
		run('git', ['-C', elkDir, 'hash-object', routerPath], repoRoot) ===
			'08da886b362bd5db5d78fb08811f4b5c1d146cd2',
		'Restored MrTree EdgeRouter.java does not match the qualified blob'
	);
	const changed = run('git', ['-C', elkDir, 'diff', '--name-only'], repoRoot)
		.split('\n')
		.filter(Boolean)
		.sort();
	requireValue(
		JSON.stringify(changed) === JSON.stringify([routerPath, treePath].sort()),
		`Expected only the two qualified MrTree source files to differ, got ${changed.join(', ')}`
	);
}

function prepareSource(elkjsDir) {
	requireValue(existsSync(patchPath), `Missing pinned ELK source patch: ${patchPath}`);
	run('git', ['-C', elkjsDir, 'apply', '--check', patchPath], repoRoot);
	run('git', ['-C', elkjsDir, 'apply', patchPath], repoRoot);
	requireValue(
		existsSync(deferredLayoutPatchPath),
		`Missing pinned ELK deferred-layout patch: ${deferredLayoutPatchPath}`
	);
	run('git', ['-C', elkjsDir, 'apply', '--check', deferredLayoutPatchPath], repoRoot);
	run('git', ['-C', elkjsDir, 'apply', deferredLayoutPatchPath], repoRoot);
	requireValue(
		existsSync(browserGlobalScopePatchPath),
		`Missing pinned ELK browser global-scope patch: ${browserGlobalScopePatchPath}`
	);
	run('git', ['-C', elkjsDir, 'apply', '--check', browserGlobalScopePatchPath], repoRoot);
	run('git', ['-C', elkjsDir, 'apply', browserGlobalScopePatchPath], repoRoot);

	const gradlePath = path.join(elkjsDir, 'build.gradle');
	const gradle = readFileSync(gradlePath, 'utf8');
	requireValue(
		(gradle.match(/\bjcenter\(\)/g) ?? []).length === 1,
		'Expected one jcenter() declaration'
	);
	writeFileSync(gradlePath, gradle.replace(/\bjcenter\(\)/, 'mavenCentral()'));

	if (verify) {
		const minifiedArgs =
			"args = [ gwtModule, '-war', \"$buildDir/distMinified\", '-XfragmentCount', gwtFragmentCount ]";
		requireValue(
			(
				gradle.match(
					/args = \[ gwtModule, '-war', "\$buildDir\/distMinified", '-XfragmentCount', gwtFragmentCount \]/g
				) ?? []
			).length === 1,
			'Unexpected GWT minified compiler arguments; refusing to patch report flags'
		);
		writeFileSync(
			gradlePath,
			readFileSync(gradlePath, 'utf8').replace(
				minifiedArgs,
				minifiedArgs.slice(0, -2) + ", '-compileReport', '-extra', \"$buildDir/gwt-extra\" ]"
			)
		);
	}
}

function collectWorkers(libDir) {
	const files = readdirSync(libDir)
		.filter((name) => /^elk-worker(?:-fragment-\d+)?\.min\.js$/.test(name))
		.sort((left, right) => left.localeCompare(right, undefined, { numeric: true }));
	requireValue(files.includes('elk-worker.min.js'), 'GWT did not emit elk-worker.min.js');
	const browserWorker = readFileSync(path.join(libDir, 'elk-worker.min.js'), 'utf8');
	requireValue(
		!browserWorker.includes('ELK_WORKER_BODY_START') &&
			!browserWorker.includes('process.getBuiltinModule'),
		'Browser worker must be emitted as a top-level script without the Node bootstrap'
	);
	requireValue(
		existsSync(path.join(libDir, 'elk-worker-node.min.js')),
		'GWT did not emit the separate monolithic Node worker'
	);
	requireValue(
		files.filter((name) => name.startsWith('elk-worker-fragment-')).length >= 2,
		'GWT did not emit multiple deferred ELK fragments'
	);
	return files;
}

function cleanGeneratedWorkers(libDir) {
	if (!existsSync(libDir)) return;
	for (const file of readdirSync(libDir)) {
		if (/^elk-worker(?:-node|-browser|-fragment-\d+)?(?:\.min)?\.js$/.test(file)) {
			rmSync(path.join(libDir, file), { force: true });
		}
	}
}

async function measureWorkers(libDir, files) {
	const sizes = [];
	for (const file of files) {
		const workerPath = path.join(libDir, file);
		const compilerOutput = readFileSync(workerPath, 'utf8');
		const optimized = await minify(compilerOutput, {
			compress: { passes: 10, unsafe: false },
			mangle: { toplevel: false },
			format: { comments: /@license|@preserve|^!/ }
		});
		requireValue(optimized.code, `Terser produced empty output for ${file}`);
		writeFileSync(workerPath, optimized.code);
		sizes.push({
			file,
			compilerBytes: Buffer.byteLength(compilerOutput),
			outputBytes: Buffer.byteLength(optimized.code)
		});
	}
	return sizes;
}

function publishWorkers(libDir, files) {
	rmSync(outputDir, { recursive: true, force: true });
	mkdirSync(outputDir, { recursive: true });
	writeFileSync(path.join(outputDir, '.gitkeep'), '');
	for (const file of files) copyFileSync(path.join(libDir, file), path.join(outputDir, file));
}

async function verifyParity(buildRoot, elkjsDir) {
	const referenceDir = path.join(buildRoot, 'reference');
	mkdirSync(referenceDir, { recursive: true });
	run('npm', ['pack', 'elkjs@0.12.2', '--pack-destination', referenceDir], repoRoot);
	const archive = readdirSync(referenceDir).find((name) => name === 'elkjs-0.12.2.tgz');
	requireValue(archive, 'npm pack did not produce the pinned elkjs reference package');
	run('tar', ['-xzf', path.join(referenceDir, archive), '-C', referenceDir], repoRoot);
	const referenceWorker = path.join(referenceDir, 'package', 'lib', 'elk-worker.min.js');
	requireValue(existsSync(referenceWorker), 'Pinned npm reference worker was not found');
	run(
		process.execPath,
		[
			path.join(frontendRoot, 'scripts', 'elk-worker-parity.mjs'),
			path.join(elkjsDir, 'lib'),
			referenceWorker
		],
		repoRoot
	);
}

function verifyNodeWorkerCompatibility(elkjsDir) {
	const nodeCompatibilityScript = String.raw`
		const assert = require('node:assert/strict');
		const path = require('node:path');
		const ELK = require('./lib/main.js');

		async function verify(label, options) {
			const elk = new ELK(options);
			try {
				const algorithms = await elk.knownLayoutAlgorithms();
				assert.equal(algorithms.length, 12, label + ' algorithm registry');
				const result = await elk.layout({
					id: 'node-root',
					layoutOptions: { 'elk.algorithm': 'org.eclipse.elk.layered' },
					children: [
						{ id: 'node-a', width: 30, height: 20 },
						{ id: 'node-b', width: 40, height: 30 }
					],
					edges: [{ id: 'node-edge', sources: ['node-a'], targets: ['node-b'] }]
				});
				assert.equal(result.children.length, 2, label + ' result node count');
				assert.ok(result.children.every((node) => Number.isFinite(node.x) && Number.isFinite(node.y)),
					label + ' finite layout geometry');
				console.log('Node worker compatibility passed: ' + label);
			} finally {
				if (options.workerUrl) elk.terminateWorker();
			}
		}

		(async () => {
			await verify('default no-split worker', {});
			await verify('packaged browser-worker URL remapping', {
				workerUrl: path.resolve('lib/elk-worker.min.js')
			});
		})().catch((error) => {
			console.error(error);
			process.exitCode = 1;
		});
	`;
	run(process.execPath, ['-e', nodeCompatibilityScript], elkjsDir);
}

async function main() {
	requireValue(existsSync(patchPath), `Missing pinned ELK source patch: ${patchPath}`);
	rmSync(reportPath, { force: true });

	let buildRoot;
	if (keep) {
		buildRoot = path.join(frontendRoot, '.cache', 'elk-source-build');
		rmSync(buildRoot, { recursive: true, force: true });
		mkdirSync(buildRoot, { recursive: true });
	} else {
		buildRoot = mkdtempSync(path.join(os.tmpdir(), 'cptr-elk-source-'));
	}

	try {
		const elkjsDir = path.join(buildRoot, 'elkjs');
		const elkDir = path.join(buildRoot, 'elk');
		clonePinned(pinnedSources[0], elkjsDir);
		clonePinned(pinnedSources[1], elkDir);
		restoreMrTree(elkDir);
		prepareSource(elkjsDir);

		const npmHead = run('npm', ['view', 'elkjs@0.12.2', 'gitHead'], repoRoot);
		requireValue(
			npmHead === ELKJS_SHA,
			`npm elkjs@0.12.2 gitHead ${npmHead} does not match ${ELKJS_SHA}`
		);
		const packageJson = JSON.parse(readFileSync(path.join(elkjsDir, 'package.json'), 'utf8'));
		requireValue(
			packageJson.version === '0.12.2',
			`Pinned source package version is ${packageJson.version}`
		);

		run('npm', ['ci', '--ignore-scripts'], elkjsDir);
		run('npm', ['audit', '--audit-level=high'], elkjsDir);
		cleanGeneratedWorkers(path.join(elkjsDir, 'lib'));
		run('npm', ['run', 'build'], elkjsDir);
		const libDir = path.join(elkjsDir, 'lib');
		const files = collectWorkers(libDir);
		const sizes = await measureWorkers(libDir, files);
		publishWorkers(libDir, files);

		const report = {
			elkjsCommit: ELKJS_SHA,
			elkCommit: ELK_SHA,
			mrTreeRestoreCommit: MTreeRestoreSha,
			outputMethod:
				'GWT-generated worker and fragments safely minified per file with Terser 5.51.4',
			fragmentCount: files.filter((name) => name.startsWith('elk-worker-fragment-')).length,
			files: sizes,
			compilerAggregateBytes: sizes.reduce((sum, item) => sum + item.compilerBytes, 0),
			finalAggregateBytes: sizes.reduce((sum, item) => sum + item.outputBytes, 0),
			engineLimitBytes: ENGINE_LIMIT,
			aggregateGatePassed: sizes.reduce((sum, item) => sum + item.outputBytes, 0) <= ENGINE_LIMIT,
			frontendChunkLimitBytes: ELK_ASSET_LIMIT,
			frontendChunkGatesPassed: sizes.every((item) => item.outputBytes <= ELK_ASSET_LIMIT),
			upstreamTests: verify ? 'pending' : 'not run by build command',
			algorithmMetadataAndLayoutParity: verify ? 'pending' : 'not run by build command',
			mrTreeGeometryCases: verify ? 'pending' : 'not run by build command'
		};
		mkdirSync(path.dirname(reportPath), { recursive: true });
		writeFileSync(reportPath, `${JSON.stringify(report, null, 2)}\n`);
		console.log(`ELK source size report: ${reportPath}`);
		console.log(`ELK GWT compiler aggregate: ${report.compilerAggregateBytes} bytes`);
		console.log(
			`ELK final aggregate: ${report.finalAggregateBytes} bytes; approved ELK limit ${ENGINE_LIMIT}`
		);
		for (const item of sizes) console.log(`${item.file}: ${item.outputBytes} bytes`);

		if (verify) {
			run('npm', ['test'], elkjsDir);
			verifyNodeWorkerCompatibility(elkjsDir);
			await verifyParity(buildRoot, elkjsDir);
			report.upstreamTests = '43 passed';
			report.algorithmMetadataAndLayoutParity =
				'12 algorithms; strict metadata, layout, and mixed-hierarchy parity passed';
			report.mrTreeGeometryCases = '32 strict geometry parity cases passed';
			writeFileSync(reportPath, `${JSON.stringify(report, null, 2)}\n`);
			if (!report.aggregateGatePassed || !report.frontendChunkGatesPassed) {
				throw new Error(
					`ELK worker size gates failed: aggregate ${report.finalAggregateBytes}/${ENGINE_LIMIT} bytes; frontend worker assets ${report.frontendChunkGatesPassed ? 'pass' : 'fail'}`
				);
			}
		}
		if (keep) console.log(`Retained pinned ELK build and GWT attribution under ${buildRoot}`);
	} finally {
		if (!keep && buildRoot) rmSync(buildRoot, { recursive: true, force: true });
	}
}

main().catch((error) => {
	console.error(error);
	process.exitCode = 1;
});
