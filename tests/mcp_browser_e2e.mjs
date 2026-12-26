/**
 * Authenticated browser qualification for the real MCP topology page.
 *
 * Run from this repository with locked frontend/backend dependencies already
 * installed: PYTHON=/path/to/python node tests/mcp_browser_e2e.mjs
 * Chromium, Vite, and the API bind only to loopback. All credentials and the
 * SQLite database exist only in a private temporary directory.
 */
import { spawn, spawnSync } from 'node:child_process';
import { once } from 'node:events';
import { mkdtempSync, readFileSync, rmSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import net from 'node:net';
import { setTimeout as sleep } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';

const repoRoot = fileURLToPath(new URL('..', import.meta.url));
const frontendRoot = path.join(repoRoot, 'cptr', 'frontend');
const frontendVite = path.join(frontendRoot, 'node_modules', 'vite', 'bin', 'vite.js');
const python = process.env.PYTHON || 'python3';
const apiPort = 9741; // Matches the checked-in Vite proxy target.
const testDataDir = mkdtempSync(path.join(tmpdir(), 'cptr-mcp-browser-e2e-'));
const chromeProfile = path.join(testDataDir, 'chromium-profile');
const childLogs = new Map();
const children = new Set();
let browser;
let cdp;
let api;
let vite;
let credentials;
let checks = 0;

function appendLog(child, channel, chunk) {
	const current = childLogs.get(child) ?? { stdout: '', stderr: '' };
	current[channel] = `${current[channel]}${chunk.toString()}`.slice(-10000);
	childLogs.set(child, current);
}

function start(command, args, options = {}) {
	const child = spawn(command, args, {
		cwd: options.cwd ?? repoRoot,
		env: options.env ?? process.env,
		stdio: ['ignore', 'pipe', 'pipe']
	});
	children.add(child);
	childLogs.set(child, { stdout: '', stderr: '' });
	child.stdout.on('data', (chunk) => appendLog(child, 'stdout', chunk));
	child.stderr.on('data', (chunk) => appendLog(child, 'stderr', chunk));
	return child;
}

function assert(condition, message) {
	if (!condition) throw new Error(message);
	checks += 1;
}

function freePort() {
	return new Promise((resolve, reject) => {
		const server = net.createServer();
		server.once('error', reject);
		server.listen(0, '127.0.0.1', () => {
			const address = server.address();
			server.close((error) => (error ? reject(error) : resolve(address.port)));
		});
	});
}

async function requireFreePort(port) {
	const server = net.createServer();
	await new Promise((resolve, reject) => {
		server.once('error', reject);
		server.listen(port, '127.0.0.1', resolve);
	});
	await new Promise((resolve, reject) =>
		server.close((error) => (error ? reject(error) : resolve()))
	);
}

async function waitFor(predicate, description, timeoutMs = 30000) {
	const started = Date.now();
	let lastError;
	while (Date.now() - started < timeoutMs) {
		try {
			const value = await predicate();
			if (value) return value;
		} catch (error) {
			lastError = error;
		}
		await sleep(200);
	}
	throw new Error(`${description} did not become ready${lastError ? `: ${lastError}` : ''}`);
}

async function waitForHttp(url, expectedStatus = 200) {
	return waitFor(
		async () => {
			const response = await fetch(url, { signal: AbortSignal.timeout(1500) });
			return response.status === expectedStatus ? response : null;
		},
		`${url} HTTP ${expectedStatus}`,
		45000
	);
}

function pythonEnv() {
	return {
		...process.env,
		CPTR_DATA_DIR: path.join(testDataDir, 'data'),
		CPTR_LOG_LEVEL: 'WARNING',
		PYTHONUNBUFFERED: '1'
	};
}

function startApi() {
	return start(
		python,
		[
			'-m',
			'uvicorn',
			'cptr.app:app',
			'--host',
			'127.0.0.1',
			'--port',
			String(apiPort),
			'--no-access-log',
			'--log-level',
			'warning'
		],
		{ env: pythonEnv() }
	);
}

async function seedCredentials() {
	const source = `
import asyncio, hashlib, json, secrets, time, uuid
from cptr.models import Auth, ControlApiKey, User
from cptr.services.api_keys import clear_api_key_cache
from cptr.utils.config import create_token
from cptr.utils.db import get_db

async def main():
    user_id = str(uuid.uuid4())
    now = int(time.time() * 1000)
    write_token = secrets.token_urlsafe(32)
    wrong_scope_token = secrets.token_urlsafe(32)
    async with await get_db() as db:
        db.add(User(id=user_id, role="admin", created_at=now))
        db.add(Auth(user_id=user_id, username="qualification-browser"))
        await db.flush()
        db.add(ControlApiKey(
            id=str(uuid.uuid4()), key_hash=hashlib.sha256(write_token.encode()).hexdigest(),
            user_id=user_id, name="isolated-browser-write", scopes=["mcp:traffic:write"], created_at=now,
        ))
        db.add(ControlApiKey(
            id=str(uuid.uuid4()), key_hash=hashlib.sha256(wrong_scope_token.encode()).hexdigest(),
            user_id=user_id, name="isolated-browser-no-scope", scopes=[], created_at=now,
        ))
        await db.commit()
    clear_api_key_cache()
    print(json.dumps({
        "writeToken": write_token,
        "wrongScopeToken": wrong_scope_token,
        "sessionToken": create_token(user_id, "qualification-browser", role="admin"),
    }))

asyncio.run(main())
`;
	const child = spawnSync(python, ['-c', source], {
		cwd: repoRoot,
		env: pythonEnv(),
		encoding: 'utf8',
		timeout: 30000
	});
	if (child.status !== 0) {
		throw new Error(
			`isolated credential setup failed (exit ${child.status}): ${child.stderr.slice(-3000)}`
		);
	}
	return JSON.parse(child.stdout.trim().split('\n').at(-1));
}

function findChromium() {
	if (process.env.CHROMIUM_BIN && existsSync(process.env.CHROMIUM_BIN))
		return process.env.CHROMIUM_BIN;
	for (const candidate of [
		'/repl/tools/bin/chromium',
		'/usr/bin/chromium',
		'/usr/bin/google-chrome',
		'/usr/bin/google-chrome-stable'
	]) {
		if (existsSync(candidate)) return candidate;
	}
	for (const candidate of ['chromium', 'google-chrome', 'google-chrome-stable']) {
		const result = spawnSync('which', [candidate], { encoding: 'utf8' });
		if (result.status === 0 && result.stdout.trim()) return result.stdout.trim();
	}
	throw new Error('Chromium was not found; set CHROMIUM_BIN to an installed browser binary.');
}

async function startBrowser(url) {
	const binary = findChromium();
	const versionResult = spawnSync(binary, ['--version'], { encoding: 'utf8', timeout: 10000 });
	if (versionResult.status !== 0) throw new Error('Chromium version check failed.');
	const profile = path.join(chromeProfile, 'profile');
	browser = start(binary, [
		'--headless=new',
		'--disable-gpu',
		'--disable-dev-shm-usage',
		'--no-first-run',
		'--no-default-browser-check',
		'--remote-debugging-address=127.0.0.1',
		'--remote-debugging-port=0',
		`--user-data-dir=${profile}`,
		'about:blank'
	]);
	const activePortFile = path.join(profile, 'DevToolsActivePort');
	await waitFor(
		() => {
			if (browser.exitCode !== null) throw new Error('Chromium exited during startup.');
			if (!existsSync(activePortFile)) return null;
			const value = readFileSync(activePortFile, 'utf8').split('\n')[0];
			return Number(value) || null;
		},
		'Chromium remote debugging endpoint',
		30000
	);
	const debuggingPort = Number(readFileSync(activePortFile, 'utf8').split('\n')[0]);
	const targetResponse = await fetch(
		`http://127.0.0.1:${debuggingPort}/json/new?${encodeURIComponent(url)}`,
		{ method: 'PUT' }
	);
	if (!targetResponse.ok)
		throw new Error(`Chromium target creation returned HTTP ${targetResponse.status}.`);
	const target = await targetResponse.json();
	cdp = await connectCdp(target.webSocketDebuggerUrl);
	return { binary, version: versionResult.stdout.trim(), debuggingPort };
}

async function connectCdp(webSocketUrl) {
	const socket = new WebSocket(webSocketUrl);
	await new Promise((resolve, reject) => {
		socket.addEventListener('open', resolve, { once: true });
		socket.addEventListener('error', reject, { once: true });
	});
	let nextId = 0;
	const pending = new Map();
	const events = new Map();
	const exceptions = [];
	socket.addEventListener('message', (event) => {
		const message = JSON.parse(event.data);
		if (message.id && pending.has(message.id)) {
			const request = pending.get(message.id);
			pending.delete(message.id);
			if (message.error) request.reject(new Error(message.error.message));
			else request.resolve(message.result ?? {});
		} else if (message.method) {
			if (message.method === 'Runtime.exceptionThrown') {
				exceptions.push(message.params?.exceptionDetails?.text ?? 'browser runtime exception');
			}
			for (const listener of events.get(message.method) ?? []) listener(message.params);
		}
	});
	return {
		exceptions,
		send(method, params = {}) {
			const id = ++nextId;
			return new Promise((resolve, reject) => {
				const timer = setTimeout(() => {
					pending.delete(id);
					reject(new Error(`CDP command timed out: ${method}`));
				}, 20000);
				pending.set(id, {
					resolve(value) {
						clearTimeout(timer);
						resolve(value);
					},
					reject(error) {
						clearTimeout(timer);
						reject(error);
					}
				});
				socket.send(JSON.stringify({ id, method, params }));
			});
		},
		waitForEvent(name, timeoutMs = 30000) {
			return new Promise((resolve, reject) => {
				const list = events.get(name) ?? [];
				const listener = (params) => {
					clearTimeout(timer);
					events.set(
						name,
						list.filter((item) => item !== listener)
					);
					resolve(params);
				};
				const timer = setTimeout(() => {
					events.set(
						name,
						list.filter((item) => item !== listener)
					);
					reject(new Error(`Browser event timed out: ${name}`));
				}, timeoutMs);
				list.push(listener);
				events.set(name, list);
			});
		},
		close() {
			socket.close();
		}
	};
}

async function evaluate(expression) {
	const response = await cdp.send('Runtime.evaluate', {
		expression,
		awaitPromise: true,
		returnByValue: true,
		userGesture: true
	});
	if (response.exceptionDetails) {
		throw new Error(response.exceptionDetails.text ?? 'browser evaluation failed');
	}
	return response.result?.value;
}

async function waitForPageText(text, timeoutMs = 20000) {
	try {
		await waitFor(
			async () => {
				const body = await evaluate('document.body?.innerText ?? ""');
				return body.includes(text);
			},
			`MCP page text "${text}"`,
			timeoutMs
		);
	} catch (error) {
		const pageState = await evaluate(`({
			url: location.href,
			title: document.title,
			body: (document.body?.innerText ?? '').slice(0, 1200)
		})`).catch(() => ({ url: 'unavailable', title: '', body: '' }));
		throw new Error(`${error.message}; page=${JSON.stringify(pageState)}`);
	}
}

function makeTrafficEvent(suffix, clientLabel = 'Qualification Browser') {
	const timestamp = Date.now();
	return {
		version: 1,
		event_id: `browser-event-${suffix}`,
		sequence: 1,
		event_type: 'session_opened',
		timestamp_ms: timestamp,
		session_id: `browser-session-${suffix}`,
		client: { id: 'chatgpt', label: clientLabel, version: 'qualification-e2e' },
		request_id: null,
		correlation_id: null,
		method: null,
		tool_name: null,
		status: 'connected',
		duration_ms: null,
		request_bytes: null,
		response_bytes: null,
		error_code: null
	};
}

async function browserPostEvent(event, token) {
	return evaluate(`(async () => {
		const response = await fetch('/api/mcp/traffic/events', {
			method: 'POST',
			headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + ${JSON.stringify(token)} },
			body: JSON.stringify({ events: [${JSON.stringify(event)}] })
		});
		return { status: response.status, body: await response.json() };
	})()`);
}

async function authenticateBrowser(origin, sessionToken) {
	await cdp.send('Network.enable');
	await cdp.send('Page.enable');
	await cdp.send('Runtime.enable');
	const cookie = await cdp.send('Network.setCookie', {
		name: 'cptr_session',
		value: sessionToken,
		url: origin,
		path: '/',
		httpOnly: true,
		secure: false,
		sameSite: 'Lax'
	});
	assert(cookie.success === true, 'browser session cookie was not set');
	const pageLoaded = cdp.waitForEvent('Page.loadEventFired');
	await cdp.send('Page.navigate', { url: `${origin}/mcp` });
	await pageLoaded;
	await waitForPageText('MCP traffic topology');
	const page = await evaluate(`({
		title: document.title,
		heading: document.querySelector('h1')?.textContent?.trim() ?? '',
		tabCount: document.querySelectorAll('[role="tab"]').length
	})`);
	assert(page.title === 'MCP / Computer', 'browser did not load the actual MCP route');
	assert(page.heading === 'MCP', 'MCP page heading did not render');
	assert(page.tabCount >= 6, 'MCP view tabs did not render');
}

async function verifyAuthorizationAndTraffic(credentials) {
	const event = makeTrafficEvent('first');
	const unauthenticated = await evaluate(`(async () => {
		const response = await fetch('/api/mcp/traffic/events', {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ events: [${JSON.stringify(event)}] })
		});
		return response.status;
	})()`);
	assert(unauthenticated === 401, 'MCP traffic ingestion accepted a request without a bearer key');

	const insufficient = await browserPostEvent(event, credentials.wrongScopeToken);
	assert(
		insufficient.status === 403,
		'MCP traffic ingestion did not reject a key without write scope'
	);

	const accepted = await browserPostEvent(event, credentials.writeToken);
	assert(
		accepted.status === 200 && accepted.body.accepted === 1,
		`scoped MCP traffic event was not accepted: HTTP ${accepted.status} ${JSON.stringify(accepted.body)}`
	);
	const duplicate = await browserPostEvent(event, credentials.writeToken);
	assert(
		duplicate.status === 200 && duplicate.body.duplicates === 1,
		'MCP traffic event retry was not idempotent'
	);

	const snapshot = await evaluate(`(async () => {
		const response = await fetch('/api/mcp/traffic/snapshot');
		return { status: response.status, body: await response.json() };
	})()`);
	assert(snapshot.status === 200, 'admin browser session could not read the MCP traffic snapshot');
	assert(
		snapshot.body.events.some((row) => row.event_id === 'browser-event-first'),
		'snapshot omitted the authenticated event'
	);
	await waitForPageText('Qualification Browser');
	await waitForPageText('traffic live');

	await evaluate(`(() => {
		const tab = [...document.querySelectorAll('[role="tab"]')].find((item) => item.textContent.trim() === 'Console');
		if (!tab) throw new Error('Console tab is missing');
		tab.click();
	})()`);
	await waitFor(
		() =>
			evaluate(
				`document.querySelector('[role="tab"][aria-selected="true"]')?.textContent?.trim() === 'Console'`
			),
		'Console tab selection'
	);
	assert(true, 'MCP console tab opened');
}

async function verifyRestartRecovery(origin, credentials) {
	await stopChild(api);
	api = startApi();
	await waitForHttp(`http://127.0.0.1:${apiPort}/api/health`);

	const loaded = cdp.waitForEvent('Page.loadEventFired');
	await cdp.send('Page.reload', { ignoreCache: true });
	await loaded;
	await waitForPageText('MCP traffic topology');

	const event = makeTrafficEvent('after-restart', 'Qualification Browser After Restart');
	const accepted = await browserPostEvent(event, credentials.writeToken);
	assert(
		accepted.status === 200 && accepted.body.accepted === 1,
		'persisted scoped API key failed after backend restart'
	);
	const snapshot = await evaluate(`(async () => {
		const response = await fetch('/api/mcp/traffic/snapshot');
		return { status: response.status, body: await response.json() };
	})()`);
	assert(snapshot.status === 200, 'persisted browser session failed after backend restart');
	assert(
		snapshot.body.events.some((row) => row.event_id === 'browser-event-after-restart'),
		'restarted backend did not recover new traffic'
	);
	await waitForPageText('Qualification Browser After Restart');
	await waitForPageText('traffic live');
}

function redactedLogs() {
	let output = '';
	for (const [child, logs] of childLogs) {
		const name = child.spawnfile ?? 'child';
		output += `\n[${name}]\n${logs.stderr}${logs.stdout}`;
	}
	for (const secret of [
		credentials?.writeToken,
		credentials?.wrongScopeToken,
		credentials?.sessionToken
	]) {
		if (secret) output = output.replaceAll(secret, '[redacted]');
	}
	return output.slice(-6000);
}

async function stopChild(child) {
	if (!child || child.exitCode !== null || child.signalCode !== null) return;
	const exited = once(child, 'exit').catch(() => undefined);
	child.kill('SIGTERM');
	await Promise.race([exited, sleep(7000)]);
	if (child.exitCode === null && child.signalCode === null) {
		child.kill('SIGKILL');
		await Promise.race([once(child, 'exit').catch(() => undefined), sleep(2000)]);
	}
	children.delete(child);
}

async function main() {
	if (!existsSync(frontendVite))
		throw new Error('Frontend dependencies are missing; run the frozen npm install first.');
	if (!existsSync(path.join(frontendRoot, 'build', 'index.html'))) {
		throw new Error(
			'Production frontend build is missing; run npm run build before the browser test.'
		);
	}
	await requireFreePort(apiPort);
	const vitePort = await freePort();
	api = startApi();
	await waitForHttp(`http://127.0.0.1:${apiPort}/api/health`);
	credentials = await seedCredentials();
	await stopChild(api);
	api = startApi();
	await waitForHttp(`http://127.0.0.1:${apiPort}/api/health`);
	vite = start(
		process.execPath,
		[frontendVite, 'preview', '--host', '127.0.0.1', '--port', String(vitePort), '--strictPort'],
		{
			cwd: frontendRoot,
			env: { ...process.env, NODE_OPTIONS: '--dns-result-order=ipv4first' }
		}
	);
	const origin = `http://127.0.0.1:${vitePort}`;
	await waitForHttp(origin);
	const browserInfo = await startBrowser(origin);
	await authenticateBrowser(origin, credentials.sessionToken);
	await verifyAuthorizationAndTraffic(credentials);
	await verifyRestartRecovery(origin, credentials);
	assert(
		cdp.exceptions.length === 0,
		`browser raised runtime exceptions: ${cdp.exceptions.join('; ')}`
	);
	console.log(`${browserInfo.version}`);
	console.log(`Authenticated MCP browser checks passed: ${checks}`);
	console.log(
		'Verified: unauthenticated and insufficient-scope rejection, scoped ingestion, idempotent retry, admin snapshot/stream, real MCP page interaction, backend restart, and credential/session preservation.'
	);
}

try {
	await main();
} catch (error) {
	console.error(`MCP browser qualification failed: ${error.message}`);
	const logs = redactedLogs();
	if (logs) console.error(logs);
	process.exitCode = 1;
} finally {
	cdp?.close();
	for (const child of [...children].reverse()) await stopChild(child);
	rmSync(testDataDir, { recursive: true, force: true });
}
