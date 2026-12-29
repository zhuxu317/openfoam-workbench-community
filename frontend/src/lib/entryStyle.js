// A deferred module runs after the HTML entry stylesheet has settled. Without
// the layout rules, mounting the viewers can cause a resize feedback loop.
export async function ensureEntryStyle(doc) {
  const link = [...doc.querySelectorAll('link[rel="stylesheet"]')].find(node => {
    const url = new URL(node.href, doc.baseURI)
    return url.origin === new URL(doc.baseURI).origin && /\/assets\/index-[\w-]+\.css$/.test(url.pathname)
  })
  // Chromium can keep a CSSStyleSheet object even for a failed fetch.
  // Check a property provided by the entry CSS, not just the link object.
  if (!link || doc.defaultView.getComputedStyle(doc.documentElement).getPropertyValue('--wb-text-body')) return
  const retry = link.cloneNode(false)
  const url = new URL(link.href, doc.baseURI)
  url.searchParams.set('retry', '1')
  retry.href = url.href
  await new Promise((resolve, reject) => {
    retry.onload = () => resolve()
    retry.onerror = () => reject(new Error('Workbench styles could not load. Check the connection and reload this page.'))
    link.replaceWith(retry)
  })
}
