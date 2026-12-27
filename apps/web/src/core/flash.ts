/* Превърта до раздел И го осветява за миг (клас mg-flash, styles.css).
 * Повод — обходът на живия интерфейс 04.12.2026: карта-число, която само превърта, изглежда мъртва,
 * когато разделът вече е на екрана. С осветяването кликът винаги дава видим отговор. */
export function flashTo(id: string, opt: ScrollIntoViewOptions = { behavior: 'smooth', block: 'start' }): void {
  const el = document.getElementById(id)
  if (!el) return
  el.scrollIntoView(opt)
  el.classList.remove('mg-flash')
  void el.offsetWidth // рестарт на анимацията при повторен клик
  el.classList.add('mg-flash')
  window.setTimeout(() => el.classList.remove('mg-flash'), 1400)
}
