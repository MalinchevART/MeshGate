/* Копиране, което работи и по http://<адрес в мрежата>: там браузърът няма navigator.clipboard и бутонът мълчеше. */
export async function copyText(text: string): Promise<boolean> {
  try { await navigator.clipboard.writeText(text); return true } catch { /* няма клипборд или право → по стария начин */ }
  const ta = document.createElement('textarea')
  ta.value = text; ta.readOnly = true; ta.style.position = 'fixed'; ta.style.opacity = '0'
  const host = document.querySelector('[role=dialog]') ?? document.body      // в прозорец фокусът не излиза от него
  host.appendChild(ta); ta.select()
  let ok = false
  try { ok = document.execCommand('copy') } catch { /* отказано */ }
  ta.remove()
  return ok
}
