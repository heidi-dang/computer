<script lang="ts">
	import McpTopology from '#lib/components/mcp/McpTopology.svelte';

	type McpView =
		'topology' | 'capability' | 'console' | 'factory' | 'memory' | 'guards' | 'services';
	type McpCapabilityOsComponent =
		typeof import('#lib/components/mcp/McpCapabilityOs.svelte').default;
	type McpConsoleComponent = typeof import('#lib/components/mcp/McpConsole.svelte').default;
	type McpDarkFactoryComponent = typeof import('#lib/components/mcp/McpDarkFactory.svelte').default;
	type McpMemoryComponent = typeof import('#lib/components/mcp/McpMemory.svelte').default;
	type McpGuardControlsComponent =
		typeof import('#lib/components/mcp/McpGuardControls.svelte').default;
	type McpServicesComponent = typeof import('#lib/components/mcp/McpServices.svelte').default;
	let view = $state<McpView>('topology');
	let focusRequestId = $state<string | null>(null);
	let focusCorrelationId = $state<string | null>(null);
	let LazyMcpCapabilityOs = $state<McpCapabilityOsComponent | null>(null);
	let LazyMcpConsole = $state<McpConsoleComponent | null>(null);
	let LazyMcpDarkFactory = $state<McpDarkFactoryComponent | null>(null);
	let LazyMcpMemory = $state<McpMemoryComponent | null>(null);
	let LazyMcpGuardControls = $state<McpGuardControlsComponent | null>(null);
	let LazyMcpServices = $state<McpServicesComponent | null>(null);
	let capabilityLoad: Promise<McpCapabilityOsComponent> | null = null;
	let consoleLoad: Promise<McpConsoleComponent> | null = null;
	let factoryLoad: Promise<McpDarkFactoryComponent> | null = null;
	let memoryLoad: Promise<McpMemoryComponent> | null = null;
	let guardControlsLoad: Promise<McpGuardControlsComponent> | null = null;
	let servicesLoad: Promise<McpServicesComponent> | null = null;

	function ensureCapability(): Promise<McpCapabilityOsComponent> {
		capabilityLoad ??= import('#lib/components/mcp/McpCapabilityOs.svelte').then(
			({ default: component }) => {
				LazyMcpCapabilityOs = component;
				return component;
			}
		);
		return capabilityLoad;
	}

	function ensureConsole(): Promise<McpConsoleComponent> {
		consoleLoad ??= import('#lib/components/mcp/McpConsole.svelte').then(
			({ default: component }) => {
				LazyMcpConsole = component;
				return component;
			}
		);
		return consoleLoad;
	}

	function ensureFactory(): Promise<McpDarkFactoryComponent> {
		factoryLoad ??= import('#lib/components/mcp/McpDarkFactory.svelte').then(
			({ default: component }) => {
				LazyMcpDarkFactory = component;
				return component;
			}
		);
		return factoryLoad;
	}

	function ensureMemory(): Promise<McpMemoryComponent> {
		memoryLoad ??= import('#lib/components/mcp/McpMemory.svelte').then(({ default: component }) => {
			LazyMcpMemory = component;
			return component;
		});
		return memoryLoad;
	}

	function ensureGuardControls(): Promise<McpGuardControlsComponent> {
		guardControlsLoad ??= import('#lib/components/mcp/McpGuardControls.svelte').then(
			({ default: component }) => {
				LazyMcpGuardControls = component;
				return component;
			}
		);
		return guardControlsLoad;
	}

	function ensureServices(): Promise<McpServicesComponent> {
		servicesLoad ??= import('#lib/components/mcp/McpServices.svelte').then(
			({ default: component }) => {
				LazyMcpServices = component;
				return component;
			}
		);
		return servicesLoad;
	}

	$effect(() => {
		if (view === 'capability' && !LazyMcpCapabilityOs) void ensureCapability();
		if (view === 'console' && !LazyMcpConsole) void ensureConsole();
		if (view === 'factory' && !LazyMcpDarkFactory) void ensureFactory();
		if (view === 'memory' && !LazyMcpMemory) void ensureMemory();
		if (view === 'guards' && !LazyMcpGuardControls) void ensureGuardControls();
		if (view === 'services' && !LazyMcpServices) void ensureServices();
	});

	function revealActivity(requestId: string | null, correlationId: string | null) {
		focusRequestId = requestId;
		focusCorrelationId = correlationId;
		view = 'console';
		void ensureConsole();
	}
</script>

<svelte:head>
	<title>MCP / Computer</title>
</svelte:head>

<div class="app-theme flex h-full min-h-0 w-full flex-col overflow-hidden">
	<header class="app-surface shrink-0 border-b px-2 py-2 sm:px-4 sm:py-2.5">
		<div class="flex min-w-0 flex-wrap items-center gap-2 sm:flex-nowrap">
			<a
				href="/"
				aria-label="Back to CPTR Home"
				class="app-interactive flex min-h-11 min-w-11 shrink-0 items-center justify-center rounded-xl sm:min-h-9 sm:min-w-9"
			>
				<svg
					viewBox="0 0 24 24"
					class="size-4 app-muted"
					fill="none"
					stroke="currentColor"
					stroke-width="2"
					aria-hidden="true"
				>
					<path stroke-linecap="round" stroke-linejoin="round" d="m15 18-6-6 6-6" />
				</svg>
			</a>

			<div class="flex min-w-0 flex-1 items-center gap-2">
				<div
					class="app-accent-surface flex size-8 shrink-0 items-center justify-center rounded-xl border"
				>
					<svg
						class="size-4 app-accent"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="1.5"
						stroke-linecap="round"
						stroke-linejoin="round"
						aria-hidden="true"
					>
						<path d="M12 22V18" /><path d="M9 3V7" /><path d="M15 3V7" />
						<path
							d="M18 7H6C5.44772 7 5 7.44772 5 8V13C5 15.7614 7.23858 18 10 18H14C16.7614 18 19 15.7614 19 13V8C19 7.44772 18.5523 7 18 7Z"
						/>
					</svg>
				</div>
				<div class="min-w-0">
					<h1 class="truncate text-sm font-semibold">MCP</h1>
					<p class="hidden truncate text-[0.68rem] app-muted sm:block">
						Live topology, Capability OS, console, Factory, memory, Guard Controls, and services
					</p>
				</div>
			</div>

			<div
				class="app-subtle-surface scrollbar-none order-3 flex w-full min-w-0 overflow-x-auto rounded-xl border p-1 sm:order-none sm:w-auto sm:max-w-none sm:shrink-0"
				role="tablist"
				aria-label="MCP view"
			>
				<button
					class="app-interactive min-h-11 min-w-max flex-1 rounded-lg px-2.5 text-xs font-medium sm:min-h-0 sm:flex-none sm:py-1.5 {view ===
					'topology'
						? 'app-interactive-active'
						: 'app-muted'}"
					role="tab"
					aria-selected={view === 'topology'}
					onclick={() => (view = 'topology')}
				>
					Topology
				</button>
				<button
					class="app-interactive min-h-11 min-w-max flex-1 shrink-0 rounded-lg px-2.5 text-xs font-medium sm:min-h-0 sm:flex-none sm:py-1.5 {view ===
					'capability'
						? 'app-interactive-active'
						: 'app-muted'}"
					role="tab"
					aria-selected={view === 'capability'}
					onclick={() => (view = 'capability')}
				>
					Capability OS
				</button>
				<button
					class="app-interactive min-h-11 min-w-max flex-1 shrink-0 rounded-lg px-2.5 text-xs font-medium sm:min-h-0 sm:flex-none sm:py-1.5 {view ===
					'console'
						? 'app-interactive-active'
						: 'app-muted'}"
					role="tab"
					aria-selected={view === 'console'}
					onclick={() => (view = 'console')}
				>
					Console
				</button>
				<button
					class="app-interactive min-h-11 min-w-max flex-1 shrink-0 rounded-lg px-2.5 text-xs font-medium sm:min-h-0 sm:flex-none sm:py-1.5 {view ===
					'factory'
						? 'app-interactive-active'
						: 'app-muted'}"
					role="tab"
					aria-selected={view === 'factory'}
					onclick={() => (view = 'factory')}
				>
					Dark Factory
				</button>
				<button
					class="app-interactive min-h-11 min-w-max flex-1 shrink-0 rounded-lg px-2.5 text-xs font-medium sm:min-h-0 sm:flex-none sm:py-1.5 {view ===
					'memory'
						? 'app-interactive-active'
						: 'app-muted'}"
					role="tab"
					aria-selected={view === 'memory'}
					onclick={() => (view = 'memory')}
				>
					Memory
				</button>
				<button
					class="app-interactive min-h-11 min-w-max flex-1 shrink-0 rounded-lg px-2.5 text-xs font-medium sm:min-h-0 sm:flex-none sm:py-1.5 {view ===
					'guards'
						? 'app-interactive-active'
						: 'app-muted'}"
					role="tab"
					aria-selected={view === 'guards'}
					onclick={() => (view = 'guards')}
				>
					Guard Controls
				</button>
				<button
					class="app-interactive min-h-11 min-w-max flex-1 shrink-0 rounded-lg px-2.5 text-xs font-medium sm:min-h-0 sm:flex-none sm:py-1.5 {view ===
					'services'
						? 'app-interactive-active'
						: 'app-muted'}"
					role="tab"
					aria-selected={view === 'services'}
					onclick={() => (view = 'services')}
				>
					Services
				</button>
			</div>
		</div>
	</header>

	<div class="min-h-0 flex-1 overflow-hidden">
		{#if view === 'topology'}
			<McpTopology onrevealactivity={revealActivity} />
		{:else if view === 'capability'}
			{#if LazyMcpCapabilityOs}
				<LazyMcpCapabilityOs />
			{:else}
				<div class="flex h-full items-center justify-center text-xs app-muted" role="status">
					Loading Capability OS…
				</div>
			{/if}
		{:else if view === 'console'}
			{#if LazyMcpConsole}
				<LazyMcpConsole {focusRequestId} {focusCorrelationId} />
			{:else}
				<div class="flex h-full items-center justify-center text-xs app-muted" role="status">
					Loading console…
				</div>
			{/if}
		{:else if view === 'factory'}
			{#if LazyMcpDarkFactory}
				<LazyMcpDarkFactory />
			{:else}
				<div class="flex h-full items-center justify-center text-xs app-muted" role="status">
					Loading factory…
				</div>
			{/if}
		{:else if view === 'memory'}
			{#if LazyMcpMemory}
				<LazyMcpMemory />
			{:else}
				<div class="flex h-full items-center justify-center text-xs app-muted" role="status">
					Loading memory…
				</div>
			{/if}
		{:else if view === 'guards'}
			{#if LazyMcpGuardControls}
				<LazyMcpGuardControls />
			{:else}
				<div class="flex h-full items-center justify-center text-xs app-muted" role="status">
					Loading guard controls…
				</div>
			{/if}
		{:else if LazyMcpServices}
			<LazyMcpServices />
		{:else}
			<div class="flex h-full items-center justify-center text-xs app-muted" role="status">
				Loading services…
			</div>
		{/if}
	</div>
</div>
