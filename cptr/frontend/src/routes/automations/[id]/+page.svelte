<script lang="ts">
	import { page } from '$app/state';
	import AutomationsPanel from '#lib/components/automations/AutomationsPanel.svelte';
	import { t } from '#lib/i18n/index.js';

	const automationId = $derived(page.params.id);
</script>

<svelte:head>
	<title>{$t('automations.automation')} / Computer</title>
</svelte:head>

<AutomationsPanel {automationId} />
