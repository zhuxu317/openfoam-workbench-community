// Background tabs can suspend animation frames. Keep the protocol heartbeat
// alive without claiming a frame that the browser has not actually presented.
export function nextVisibleFrame(timeoutMs = 500) {
  if (document.visibilityState !== 'visible') return Promise.resolve(false)
  return new Promise(resolve => {
    const timer = setTimeout(() => { cancelAnimationFrame(frame); resolve(false) }, timeoutMs)
    const frame = requestAnimationFrame(() => {
      clearTimeout(timer)
      resolve(document.visibilityState === 'visible')
    })
  })
}

export function rowIsExposed(element) {
  if (!element?.isConnected) return false
  const { left, top, width, height } = element.getBoundingClientRect()
  const hit = document.elementFromPoint(left + width / 2, top + height / 2)
  return Boolean(width && height && hit && element.contains(hit))
}
