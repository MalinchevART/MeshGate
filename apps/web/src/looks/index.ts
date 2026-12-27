/* РЕГИСТРАЦИЯ НА ОБЛИЦИ — два облика: „NOC (графики)“ и „Метро“. Нов облик: папка looks/<id>/index.ts (export default Look),
 * после импорт и registerLook тук. Виж docs/ui/looks.md. */
import noc from './noc'
import spatial from './spatial'
import { registerLook } from './registry'

registerLook(noc)
registerLook(spatial)
export { LOOKS, getLook, resolvePage } from './registry'
