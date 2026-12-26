<script lang="ts">
	import { appVersion, showChangelog } from '#lib/stores.js';
	import { session, clearSession } from '#lib/session.js';
	import { t } from '#lib/i18n/index.js';
	import { keybindings, formatChord } from '#lib/stores/keybindings.js';
	import DropdownMenu from './DropdownMenu.svelte';

	interface Props {
		onsettings: (tab?: string) => void;
		onsysteminfo: () => void;
	}

	let { onsettings, onsysteminfo }: Props = $props();
	let showMenu = $state(false);
	let menuButtonEl: HTMLButtonElement | undefined = $state();
	const FEATURE_REQUEST_URL = 'https://github.com/open-webui/computer/issues/new/choose';

	function openSettings(tab?: string) {
		showMenu = false;
		onsettings(tab);
	}

	function openSystemInfo() {
		showMenu = false;
		onsysteminfo();
	}
</script>

<div class="relative px-1.5 pb-1.5 shrink-0">
	<div
		class="footer-profile app-interactive flex w-full items-center rounded-xl transition-colors duration-100"
	>
		<button
			bind:this={menuButtonEl}
			class="touch-target flex min-w-0 flex-1 items-center gap-2.5 min-h-9 px-2.5 text-xs font-medium text-gray-500 hover:text-gray-700 dark:hover:text-gray-300"
			onclick={() => (showMenu = !showMenu)}
			aria-label={$t('sidebar.settings')}
		>
			<img
				src={$session?.profile_image_url || '/user.png'}
				alt="Avatar"
				class="w-5 h-5 rounded-full object-cover shrink-0"
			/>
			<span class="truncate"
				>{$session?.display_name || $session?.username || $t('sidebar.settings')}</span
			>
		</button>
		{#if $appVersion}
			<button
				type="button"
				onclick={() => showChangelog.set(true)}
				class="mr-2 shrink-0 text-[0.625rem] text-gray-400 dark:text-gray-600 hover:text-gray-500 dark:hover:text-gray-400 font-mono hover:underline cursor-pointer"
				aria-label={`Version ${$appVersion}`}
			>
				v{$appVersion}
			</button>
		{/if}
	</div>
</div>

{#if showMenu && menuButtonEl}
	<DropdownMenu
		anchor={menuButtonEl}
		matchWidth
		items={[
			...($session
				? [
						{
							label: $session.display_name || $session.username,
							image: $session.profile_image_url || '/user.png',
							onclick: () => openSettings('account')
						}
					]
				: []),
			...($session ? [{ divider: true, label: '', onclick: () => {} }] : []),
			{
				label: $t('sidebar.settings'),
				icon: 'settings',
				shortcut: formatChord($keybindings.openSettings),
				onclick: () => openSettings()
			},
			{
				label: $t('system.infoTitle'),
				icon: 'info',
				onclick: openSystemInfo
			},
			{
				label: $t('sidebar.suggestFeature'),
				icon: 'external-link',
				onclick: () => window.open(FEATURE_REQUEST_URL, '_blank', 'noopener,noreferrer')
			},
			{ divider: true, label: '', onclick: () => {} },
			{ label: $t('sidebar.logOut'), icon: 'log-out', onclick: clearSession }
		]}
		onclose={() => (showMenu = false)}
	/>
{/if}

<style>
	.footer-profile:hover {
		background: var(--app-hover);
	}

	@media (max-width: 767px) {
		.footer-profile {
			min-height: 2.75rem;
		}
	}
</style>
