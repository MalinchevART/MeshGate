/* Размерът на текста е мащаб на цялата страница (core/prefs). getBoundingClientRect и мишката са в екранни пиксели, а рисунките са в пиксели на страницата:
 * всяка мярка минава оттук, иначе при „Голям“ текст графиките излизат извън екрана и посочването се разминава. */
export const uiZoom = (): number => Number((document.body?.style as unknown as { zoom?: string })?.zoom) || 1
export function rectOf(el: Element) { const r = el.getBoundingClientRect(), z = uiZoom(); return { left: r.left / z, top: r.top / z, right: r.right / z, bottom: r.bottom / z, width: r.width / z, height: r.height / z } }
/** мястото на мишката спрямо елемента, в пикселите на рисунката */
export function ptIn(el: Element, e: { clientX: number; clientY: number }) { const r = el.getBoundingClientRect(), z = uiZoom(); return { x: (e.clientX - r.left) / z, y: (e.clientY - r.top) / z } }
