<template><div class="property-actions"><slot /></div></template>
<style scoped>
.property-actions { display:flex; flex-wrap:wrap; align-items:center; gap:6px; padding-top:6px; border-top:1px solid #e2e8f0; }
.property-actions :deep(button) { display:inline-flex; align-items:center; justify-content:center; gap:4px; padding:5px 8px; border:1px solid #cbd5e1; border-radius:4px; background:white; color:#334155; font-size:11px; }
.property-actions :deep(button[data-primary]) { background:#2563eb; border-color:#2563eb; color:white; }
.property-actions :deep(button:disabled) { opacity:.45; cursor:default; }
.property-actions :deep(button:not(:disabled):hover) { border-color:#2563eb; }
</style>
