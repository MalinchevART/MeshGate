/* Помощта по теми и по страници (NOC и Метро): вляво кратко, вдясно подробно за избраното, „Прочети повече“ добавя стъпките.
 * Избраният изглед и избраната тема са оранжеви в цялото си поле (theme/buttons.css). Текстовете: help.<тема>.body / .det и hlp.p.<страница>. */
import { useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { HELP, helpHay } from '../../core/help'
import type { HelpEntry } from '../../core/help'
import { buildNav } from '../../core/nav'
import { can } from '../../core/perms'
import type { Perms } from '../../core/perms'
import { Link, useRoute } from '../../core/router'
import { resolvePath } from '../../core/routes'
import type { RouteDef } from '../../core/routes'
import { hasKey, t, useLang } from '../../i18n'
import { HelpQ } from './help'
import type { GuideSection } from './help'
import type { ItUi } from './integrations/IntegrationsScreen'
import { guideId, guideSections } from './RouteGuide'
import './helptopics.css'

type View = 'cards' | 'list' | 'map'
const LS = 'mg.help.view'
const readView = (): View => { try { const v = localStorage.getItem(LS); return v === 'list' || v === 'map' ? v : 'cards' } catch { return 'cards' } }

/** „Точки“ и „Тестова мрежа“ пазят ръководството си под pt.g / tn.g; останалите — под g.<страница> */
const steps = (base: string) => [1, 2, 3, 4, 5, 6, 7, 8].map((i) => `${base}${i}`).filter(hasKey).map((k) => t(k))
function sectionsOf(r: RouteDef | null): GuideSection[] {
  if (!r) return []
  const id = guideId(r)
  if (id) return guideSections(id)
  const p = r.id === 'points' || r.id === 'point' ? 'pt.g' : null
  if (!p || !hasKey(`${p}.what_b`)) return []
  return [{ title: t(`${p}.what`), body: <p>{t(`${p}.what_b`)}</p> }, ...(['set', 'start'] as const).map((s) => ({ title: t(`${p}.${s}`), steps: steps(`${p}.${s}`) })).filter((s) => s.steps.length)]
}

interface Item { id: string; title: string; brief: string; detail: ReactNode; more: GuideSection[]; to?: string; where?: string; path?: string }

function topic(h: HelpEntry, perms: Perms): Item {
  const r = h.route ? resolvePath(h.route)?.route ?? null : null
  const own = steps(`help.${h.id}.m`), page = sectionsOf(r)
  return { id: `t:${h.id}`, title: t(h.titleKey), brief: t(h.bodyKey), detail: <p>{t(`help.${h.id}.det`)}</p>, where: h.whereKey ? t(h.whereKey) : undefined,
    to: h.route && can(perms, r?.module) ? h.route : undefined,
    more: [...(own.length ? [{ title: t('hlp.how'), steps: own }] : []), ...page.map((s, i) => (i === 0 ? { ...s, title: t('hlp.page', { p: r ? t(r.titleKey) : '' }) } : s))] }
}
function page(r: RouteDef): Item {
  const s = sectionsOf(r)
  return { id: `p:${r.id}`, title: t(r.titleKey), brief: hasKey(`hlp.p.${r.id}`) ? t(`hlp.p.${r.id}`) : '', detail: s[0]?.body ?? null, more: s.slice(1), to: r.path, path: r.path }
}

export default function HelpTopics({ perms, Panel, children }: { perms: Perms; Panel: ItUi['Panel']; children?: ReactNode }) {
  useLang()
  const [view, setViewS] = useState<View>(readView)
  const setView = (v: View) => { setViewS(v); try { localStorage.setItem(LS, v) } catch { /* по желание */ } }
  const [q, setQ] = useState('')
  const query = useRoute().query, wantPage = query.get('page')
  const want = query.get('topic') ? `t:${query.get('topic')}` : wantPage ? `p:${wantPage}` : null   // бутонът „? Помощ“ → /help?page=…
  const [sel, setSel] = useState<string | null>(want)
  const [more, setMore] = useState(!!wantPage)
  const box = useRef<HTMLDivElement | null>(null)
  const needle = q.trim().toLowerCase()
  const topics = HELP.filter((h) => !needle || `${helpHay(h, t)} ${t(`help.${h.id}.det`)}`.toLowerCase().includes(needle)).map((h) => topic(h, perms))
  const secs = useMemo(() => buildNav(perms), [perms]).map((s) => ({ key: s.group, title: t(s.titleKey), items: s.items.map(page).filter((x) => !needle || `${x.title} ${x.brief}`.toLowerCase().includes(needle)) })).filter((s) => s.items.length)
  const all = [...HELP.map((h) => topic(h, perms)), ...buildNav(perms).flatMap((s) => s.items).map(page)]
  const cur = all.find((x) => x.id === sel) ?? null
  const shown = view === 'map' ? secs.reduce((a, s) => a + s.items.length, 0) : topics.length
  useEffect(() => { setMore(!!wantPage && sel === `p:${wantPage}`) }, [sel, wantPage])
  useEffect(() => { if (want) setSel(want); if (wantPage) setViewS('map') }, [want, wantPage])   // Ctrl+K → /help?topic=…
  const pick = (id: string) => { setSel(id); if (box.current && window.innerWidth < 1100) requestAnimationFrame(() => box.current?.scrollIntoView({ block: 'start', behavior: 'smooth' })) }
  const open = (x: Item) => x.to && <Link to={x.to} className="ui-btn ui-btn--sm" onClick={(e: any) => e.stopPropagation()}>{t('help.open')} →</Link>
  const Card = ({ x }: { x: Item }) => (
    <article className={`hlp-it${sel === x.id ? ' on' : ''}`} id={x.id.startsWith('t:') ? `help-${x.id.slice(2)}` : undefined}>
      <button type="button" className="hlp-it__b" aria-pressed={sel === x.id} title={t('hlp.see')} onClick={() => pick(x.id)}><b>{x.title}</b>{x.path && <code>{x.path}</code>}<span>{x.brief}</span></button>
      {open(x)}
    </article>)
  return (
    <div className="hlp">
      <Panel title={t('help.topics')} sub={t('help.intro')}>
        <div className="hlp-top">
          <div className="ui-tabs" role="group">{(['cards', 'list', 'map'] as const).map((v) => <button key={v} type="button" className={view === v ? 'on' : ''} aria-pressed={view === v} onClick={() => setView(v)}>{t(`hlp.${v}`)}</button>)}</div>
          <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('noc.help.search')} aria-label={t('noc.help.search')} /><span className="hlp-n">{shown}<HelpQ text={t('h.help.count')} /></span>
        </div>
        {!shown && <p>{t('noc.help.none')}</p>}
        {view === 'map' ? secs.map((s) => <section key={s.key} className="hlp-sec"><h3>{s.title}</h3><div className="hlp-grid">{s.items.map((x) => <Card key={x.id} x={x} />)}</div></section>)
          : <div className={view === 'list' ? 'hlp-list' : 'hlp-grid'}>{topics.map((x) => <Card key={x.id} x={x} />)}</div>}
      </Panel>
      <div className="hlp-side">
        <div ref={box} className={`hlp-detail${cur ? ' on' : ''}`} key={cur?.id ?? 'none'} aria-live="polite">
          <Panel title={cur ? cur.title : t('hlp.pick')}>
            {!cur ? <p>{t('hlp.pick_t')}</p> : (
              <div className="hlp-body">
                <p className="hlp-lead">{cur.brief}</p>
                {cur.detail}
                {cur.where && <p><b>{t('hlp.where')}:</b> {cur.where}</p>}
                {more && cur.more.map((s, i) => <section key={i}><h4>{s.title}</h4>{s.body}{s.steps && <ol>{s.steps.map((x, j) => <li key={j}>{x}</li>)}</ol>}</section>)}
                <div className="hlp-btns">
                  {!!cur.more.length && <button type="button" className={`ui-btn${more ? '' : ' ui-btn--go'}`} aria-expanded={more} onClick={() => setMore(!more)}>{t(more ? 'hlp.less' : 'hlp.more')}</button>}
                  {cur.to && <Link to={cur.to} className="ui-btn">{t('help.open')} →</Link>}
                </div>
              </div>)}
          </Panel>
        </div>
        {children}
      </div>
    </div>)
}
