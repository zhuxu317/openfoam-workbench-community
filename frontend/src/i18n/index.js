import { reactive, watch } from 'vue'
import { createI18n } from 'vue-i18n'
import { messages } from './messages.js'

export const preferenceKey = 'ofw:ui-language:v1'
export const languages = reactive([
  { code: 'en', name: 'English', available: true },
  { code: 'zh-CN', name: '简体中文', available: true },
  { code: 'ja', name: '日本語', available: false },
  { code: 'ko', name: '한국어', available: false },
])
function initialLocale() {
  try {
    const saved = globalThis.localStorage?.getItem(preferenceKey)
    if (languages.some(l => l.available && l.code === saved)) return saved
    return /^zh(?:-|$)/i.test(globalThis.navigator?.language || '') ? 'zh-CN' : 'en'
  }
  catch { return 'en' }
}
const missing = new Map()
export const i18n = createI18n({ legacy: false, locale: initialLocale(), fallbackLocale: 'en', messages, missingWarn: false, fallbackWarn: false })
export const locale = i18n.global.locale
export function uiText(key, params = {}) {
  if (!i18n.global.te(key, locale.value)) {
    const id = `${locale.value}:${key}`
    missing.set(id, { locale: locale.value, key, count: (missing.get(id)?.count || 0) + 1 })
  }
  return i18n.global.t(key, params)
}
export const missingTranslations = () => [...missing.values()]
export function setLanguage(code) {
  if (!languages.some(l => l.available && l.code === code)) return false
  locale.value = code
  try { globalThis.localStorage?.setItem(preferenceKey, code) } catch { /* Display remains usable without storage. */ }
  return true
}
watch(locale, code => { if (globalThis.document) globalThis.document.documentElement.lang = code }, { immediate: true })
export function formatDate(value, options = {}) {
  const date = new Date(value)
  if (!Number.isFinite(date.getTime())) return '—'
  return new Intl.DateTimeFormat(locale.value, { dateStyle: 'medium', timeStyle: 'short', ...options }).format(date)
}
export function formatCount(value, options = {}) { return new Intl.NumberFormat(locale.value, options).format(value) }
export function displayMessage(message) { return message?.key ? uiText(message.key, message.params) : message }
export function reasonMessage(key) { return { reasonKey: key, reason: i18n.global.t(key, {}, { locale: 'en' }) } }
export function labelById(module, id, fallback = id) { const key = `${module}.${id}`; return i18n.global.te(key, 'en') ? uiText(key) : fallback }
export function catalogLabel(module, id, original) { return locale.value === 'en' ? original : labelById(module, id, original) }
export function registerLanguage(code, name, resources) {
  if (!/^[a-z]{2}(?:-[A-Z]{2})?$/.test(code) || !name || !resources) throw new Error('Invalid language pack')
  i18n.global.setLocaleMessage(code, resources)
  const existing = languages.find(l => l.code === code)
  if (existing) Object.assign(existing, { name, available: true }); else languages.push({ code, name, available: true })
  try { if (globalThis.localStorage?.getItem(preferenceKey) === code) setLanguage(code) } catch { /* Optional browser preference. */ }
}

// Getters keep existing semantic message namespaces reactive in computed/render code.
function namespace(module) { return new Proxy({}, { get: (_, key) => uiText(`${module}.${String(key)}`) }) }
export const uiMessages = Object.fromEntries(['common', 'geometry', 'mesh', 'physics', 'run', 'results'].map(m => [m, namespace(m)]))
uiMessages.caseGuide = new Proxy({}, { get: (_, key) => uiText('project.guide' + String(key)[0].toUpperCase() + String(key).slice(1)) })
