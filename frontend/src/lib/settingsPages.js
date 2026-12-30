import { computed, provide, shallowReactive, shallowRef } from 'vue'

export const settingsPagesKey = Symbol('settings-pages')

export function provideSettingsPages(active, reveal, covered) {
  const host = shallowRef(null)
  const stack = shallowReactive([])
  const paused = shallowReactive([])
  const target = computed(() => active() ? host.value : null)
  function show(page) {
    reveal()
    remove(page)
    stack.push(page)
  }
  function remove(page) {
    for (const list of [stack, paused]) {
      const index = list.indexOf(page)
      if (index >= 0) list.splice(index, 1)
    }
  }
  function dismiss() {
    for (const page of stack.slice().reverse()) {
      if (page.resumeLabel) {
        remove(page)
        paused.push(page)
      } else page.close(false)
    }
  }
  provide(settingsPagesKey, { target, stack, show, remove, covered })
  return { host, paused, dismiss, occupied: computed(() => stack.length > 0) }
}
