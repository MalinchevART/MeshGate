/* Е1ж — „ново за първи път, докато екранът е отворен“ (чиста функция): първото зареждане не се брои; ново остава 4 s. */
export type NewIds = { known: Set<string> | null; fresh: Map<string, number> }
export function newIdsStep(st: NewIds, ids: string[], ready: boolean, now: number): Set<string> {
  if (ready) {
    if (!st.known) st.known = new Set(ids)
    else for (const id of ids) if (!st.known.has(id)) { st.known.add(id); st.fresh.set(id, now) }
  }
  for (const [id, t0] of st.fresh) if (now - t0 > 4000) st.fresh.delete(id)
  return new Set(st.fresh.keys())
}
