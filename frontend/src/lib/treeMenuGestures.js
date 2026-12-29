import { onBeforeUnmount, onMounted, shallowRef, watch } from 'vue'

const menuRow = '[data-tree-menu]'
const menuSelector = '[data-row-popup]'
function targetRow(target) {
  const row = target.closest(menuRow)
  if (!row || target.closest('input, textarea, select, [contenteditable], .tree-status-help, .tree-status')) return
  const button = target.closest('button')
  if (button && button !== row && !button.matches('[data-row-label]')) return
  return row
}

// Reuse the row's own contextmenu handler, including its capability and case checks.
export function requestRowMenu(row) {
  if (!row?.isConnected || row.disabled) return
  row.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }))
}

export function useTreeMenuGestures(tree, active, dismiss) {
  const trigger = shallowRef(null)
  let press, suppress, events, anchor
  function cancel(blockClick = true) {
    if (!press) return
    clearTimeout(press.timer)
    if (blockClick) suppress = press.row
    press = null
  }
  function down(event) {
    cancel()
    if (!event.isPrimary) return
    suppress = null
    if (event.button !== 0 || event.ctrlKey || !tree.value.contains(event.target)) return
    const row = targetRow(event.target)
    if (!row) return
    trigger.value = null
    const { pointerId, clientX, clientY } = event
    press = { row, pointerId, clientX, clientY, timer: setTimeout(() => {
      cancel()
      if (row.contains(document.elementFromPoint(clientX, clientY))) requestRowMenu(row)
    }, 500) }
  }
  function move(event) {
    if (press?.pointerId === event.pointerId &&
        Math.hypot(event.clientX - press.clientX, event.clientY - press.clientY) >= 8) cancel()
  }
  function swallow(event) {
    if (!suppress || !event.detail || !(suppress.contains(event.target) || event.target.closest?.(menuSelector))) return
    event.preventDefault()
    event.stopImmediatePropagation()
  }
  function track(event) {
    const row = targetRow(event.target)
    if (event.target.closest('.tree-row-more')) return
    trigger.value = null
    if (!row || active.value || row.closest('.result-tree-row')) return
    const box = (row.querySelector('[data-row-label]') || row).getBoundingClientRect()
    const add = row.parentElement.querySelector(':scope > .tree-add-button')
    const end = row.matches('.tree-group-header') && add ? Math.min(box.right, add.getBoundingClientRect().left) : box.right
    const status = row.querySelector('.tree-status-help, .tree-status')?.getBoundingClientRect()
    const right = status?.width && end - status.right < 26 ? status.left : end
    trigger.value = { row, left: right - 25, top: (box.top + box.bottom)/2 - 11 }
  }
  function keydown(event) {
    if (event.key === 'Escape') {
      cancel()
      if (active.value) { event.preventDefault(); dismiss() }
      return
    }
    if (event.key === 'ContextMenu' || (event.shiftKey && event.key === 'F10')) {
      const row = event.target instanceof Element && tree.value.contains(event.target) && targetRow(event.target)
      if (row) { event.preventDefault(); event.stopPropagation(); requestRowMenu(row) }
    }
    const menu = event.target.closest?.(menuSelector)
    if (!menu || !['ArrowUp','ArrowDown','Home','End'].includes(event.key)) return
    const buttons = Array.from(menu.querySelectorAll('button:not(:disabled)'))
    const step = event.key === 'ArrowDown' ? 1 : -1
    const index = event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length-1 :
      (buttons.indexOf(event.target) + step + buttons.length) % buttons.length
    event.preventDefault()
    buttons[index]?.focus()
  }

  watch(active, (menu, previous) => {
    trigger.value = null
    if (!menu) {
      anchor = null
      const row = previous?.element
      if (row?.isConnected) (row.querySelector('[data-row-label]') || row).focus({preventScroll:true})
      return
    }
    const box = (menu.element.querySelector('[data-row-label]') || menu.element).getBoundingClientRect()
    menu.x = Math.max(8, Math.min(window.innerWidth - 232, box.right - 12))
    menu.y = Math.max(8, box.top)
    anchor = { element:menu.element, top:menu.element.getBoundingClientRect().top }
  }, { flush:'sync' })

  watch(active, menu => {
    if (!menu) return
    const popup = document.querySelector(menuSelector)
    if (!popup || active.value !== menu) return
    menu.y = Math.max(8, Math.min(menu.y, window.innerHeight - popup.offsetHeight - 8))
    popup.querySelector('button:not(:disabled)')?.focus({ preventScroll:true })
  }, { flush:'post' })

  onMounted(() => {
    events = new AbortController()
    const listen = (element, name, fn) => element.addEventListener(name, fn, { capture:true, signal:events.signal })
    listen(tree.value, 'pointerover', track)
    listen(tree.value, 'focusin', track)
    listen(tree.value, 'pointerleave', event => { if (!event.relatedTarget?.closest?.('.tree-row-more')) trigger.value = null })
    listen(tree.value, 'contextmenu', event => {
      if (event.isTrusted && (event.pointerType === 'touch' || (press && event.target.closest(menuRow) === press.row))) {
        event.preventDefault()
        event.stopPropagation()
      } else cancel()
    })
    listen(window, 'keydown', keydown)
    listen(window, 'pointerdown', down)
    listen(window, 'pointermove', move)
    listen(window, 'pointerup', event => { if (press?.pointerId === event.pointerId) cancel(false) })
    for (const name of ['click','dblclick']) listen(window, name, swallow)
    for (const name of ['wheel','scroll','dragstart','pointercancel','resize','blur']) {
      listen(window, name, event => {
        if (name === 'blur' && event.target !== window) return
        cancel()
        trigger.value = null
        if (name === 'scroll' && active.value && event.target instanceof Node && tree.value.contains(event.target) &&
            anchor?.element.getBoundingClientRect().top !== anchor?.top) dismiss()
      })
    }
  })
  onBeforeUnmount(() => { cancel(); events?.abort() })
  return trigger
}
