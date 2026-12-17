const hint = document.createElement('kbd')
hint.textContent = '/'
hint.setAttribute('aria-hidden', 'true')
search.after(hint)
search.setAttribute('aria-keyshortcuts', '/')

let previous = null
document.addEventListener('keydown', event => {
  if (event.isComposing || event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return
  if (event.key === '/' && !event.shiftKey && !event.target.isContentEditable &&
      !event.target.closest('input, textarea, select')) {
    event.preventDefault()
    previous = document.activeElement
    search.focus()
  } else if (event.key === 'Escape' && event.target === search) {
    event.preventDefault()
    if (search.value) {
      search.value = ''
      filterPapers()
    } else {
      const target = previous
      search.blur()
      target?.focus()
    }
  }
})
search.addEventListener('blur', () => { previous = null })
