<script setup>
import { languages, locale, setLanguage, uiText } from '../i18n/index.js'
</script>
<template>
  <label class="language-selector"><span class="sr-only">{{ uiText('common.language') }}</span>
    <select :value="locale" :aria-label="uiText('common.language')" data-testid="language-selector" @change="setLanguage($event.target.value)">
      <option v-for="language in languages.filter(l => l.available)" :key="language.code" :value="language.code">{{ language.name }}</option>
    </select>
  </label>
</template>
<style scoped>
.language-selector select{max-width:140px;min-height:32px;border:1px solid #cbd5e1;border-radius:4px;background:white;color:#334155;padding:4px 6px;font:12px inherit}
</style>
