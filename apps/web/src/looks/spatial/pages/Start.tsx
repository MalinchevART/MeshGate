/* Първи старт = метро линия от 7 спирки: всяка спирка е стъпка, проверява се по живите данни (✔), и води там, където се прави.
 * Помощ = „пътеводител“: търсачка, карта на станциите (всички екрани), знаците на картата, клавиши. */
import { SetupPanel } from '../../_shared/SetupJournal'
import { can } from '../../../core/perms'
import HelpTopics from '../../_shared/HelpTopics'
import { useState } from 'react'
import { Glyph, MG_BUILD, MG_COMMIT, VizSwitch } from '../../../components/kit'
import { GLYPHS, GROUP_TITLES } from '../../../core/glyphs'
import type { GlyphGroup } from '../../../core/glyphs'
import { useLive } from '../../../core/live'
import { GUARD_IDS } from '../data'
import { RELEASES } from '../../../core/releases'
import { Link, navigate } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import { useShell } from '../../shellContext'
import type { PageProps } from '../../types'
import { useNetCtx } from '../net'
import { PageHead, SpPanel } from '../kit'
import { HelpQ } from '../../_shared/help'

interface Step { id: string; done: boolean; to: string; act?: () => void; facts: string }

export function SpWizard(_p: PageProps) {
  useLang()
  const net = useNetCtx()
  const { me, defaultPassword, openPassword } = useShell()
  const brk = useLive<{ node_up?: boolean; connections?: number }>('/v1/broker/status', { interval: 10_000 })
  const ch = useLive<unknown[]>(can(me.perms, 'automation') ? '/v1/channels' : null, { interval: 20_000 })
  const us = useLive<unknown[]>(can(me.perms, 'accounts') ? '/v1/admin/users' : null, { interval: 30_000 })
  const brs = net.bridges.filter((b) => !b.direct)
  const own = net.gateways.filter((g) => g.zone === 'own').length
  const stopsAll = brs.reduce((a, b) => a + b.stops, 0)
  const steps: Step[] = [
    { id: 'pw', done: !defaultPassword, to: '/me', act: openPassword, facts: defaultPassword ? t('sp2.wiz.f_pw_no') : t('sp2.wiz.f_pw_ok') },
    { id: 'broker', done: brk.data != null && brk.data.node_up !== false, to: '/broker', facts: t('sp2.wiz.f_broker', { n: brk.data?.connections ?? 0 }) },
    { id: 'gw', done: own > 0, to: '/gateways', facts: t('sp2.wiz.f_gw', { n: own, m: net.gateways.length }) },
    { id: 'bridge', done: brs.some((b) => b.enabled && b.health === 'up'), to: '/bridges', facts: t('sp2.wiz.f_bridge', { n: brs.filter((b) => b.health === 'up').length, m: brs.length }) },
    { id: 'guards', done: stopsAll > 0, to: brs[0] ? `/bridges/${brs[0].key}` : '/bridges', facts: t('sp2.wiz.f_guards', { n: stopsAll, m: brs.length * GUARD_IDS.length }) },
    { id: 'notify', done: !can(me.perms, 'automation') || (ch.data ?? []).length > 0, to: '/automation', facts: t('sp2.wiz.f_notify', { n: (ch.data ?? []).length }) },
    { id: 'user', done: !can(me.perms, 'accounts') || (us.data ?? []).length > 1, to: '/admin/users', facts: t('sp2.wiz.f_user', { n: (us.data ?? []).length }) },
  ]
  const firstOpen = steps.findIndex((s) => !s.done)
  const [cur, setCur] = useState(Math.max(0, firstOpen))
  const s = steps[cur]
  const done = steps.filter((x) => x.done).length
  // администраторът има подробната линия с журнал; останалите виждат кратката проверка
  if (can(me.perms, 'admin', 'configure')) return <div className="sp-page"><PageHead title={t('nav.wizard')} sub={t('su.foot')} /><SpPanel title={t('su.title')}><div className="su-metro"><SetupPanel me={me} /></div></SpPanel></div>
  return (
    <div className="sp-page">
      <PageHead kicker={t('sp2.wiz.kicker', { d: done, n: steps.length })} title={t('nav.wizard')} sub={t('sp2.wiz.sub')} />
      {done === steps.length && <div className="sp-lead sp-lead--ok"><div className="sp-lead__k">✔ {t('sp2.wiz.all_k')}</div><h2>{t('sp2.wiz.all')}</h2><p>{t('sp2.wiz.all_d', { g: net.totals.active, l: brs.length, s: stopsAll })}</p></div>}
      <SpPanel>
        <VizSwitch id="sp-wiz" defaultView="line" views={[
          { id: 'line', label: t('sp2.wiz.v_line'), render: () => (
            <div className="sp-wiz">
              <ol className="sp-wiz__line">{steps.map((x, i) => <li key={x.id} className={`${x.done ? 'done' : ''}${i === cur ? ' on' : ''}`}><button type="button" onClick={() => setCur(i)} aria-current={i === cur ? 'step' : undefined}>{i + 1}. {t(`sp2.wiz.${x.id}`)}<small>{x.done ? `✔ ${t('sp2.wiz.done')}` : t('sp2.wiz.todo')}</small></button></li>)}</ol>
              <div className="sp-wiz__body">
                <div className="sp-kicker">{t('sp2.wiz.stop', { n: cur + 1, m: steps.length })}</div>
                <h2>{t(`sp2.wiz.${s.id}`)}</h2>
                <p>{t(`sp2.wiz.${s.id}_d`)}</p>
                <div className={`sp-check${s.done ? ' ok' : ''}`}><i>{s.done ? '✔' : '…'}</i>{s.facts}<HelpQ text={t('h.wizard.check')} /></div>
                <div className="sp-chips">
                  <button type="button" className="sp-btn sp-btn--go sp-btn--big" onClick={() => (s.act ? s.act() : navigate(s.to))}>{s.done ? t('sp2.wiz.review') : t('sp2.wiz.do')} →</button>
                  {cur < steps.length - 1 && <button type="button" className="sp-btn sp-btn--big" onClick={() => setCur(cur + 1)}>{t('sp2.wiz.next')} ▶</button>}
                </div>
              </div>
            </div>) },
          { id: 'table', label: t('sp.viz.table'), render: () => (
            <table className="sp-table"><tbody>{steps.map((x, i) => <tr className="sp-go" key={x.id} onClick={() => setCur(i)}><td>{i + 1}</td><td><b>{t(`sp2.wiz.${x.id}`)}</b><div className="sp-dim">{x.facts}</div></td><td>{x.done ? '✔' : '—'}</td><td><button type="button" className="sp-btn sp-btn--sm" onClick={() => (x.act ? x.act() : navigate(x.to))}>{t('sp2.wiz.do')} →</button></td></tr>)}</tbody></table>) },
        ]} />
      </SpPanel>
    </div>
  )
}

const KEYS: [string[], string][] = [[['Ctrl', 'K'], 'help.key_search'], [['Esc'], 'sp2.help.k_esc'], [['J', 'K'], 'sp2.help.k_queue'], [['Ctrl', '🖱'], 'sp2.help.k_zoom'], [['↑', '↓', 'Enter'], 'help.key_nav']]
const METRO: [string, string, string][] = [['━', 'sp.leg.line', 'sp.leg.line_d'], ['◯', 'sp.leg.station', 'sp.leg.station_d'], ['⬭', 'sp.leg.interchange', 'sp.leg.interchange_d'], ['◉', 'sp.leg.guard', 'sp.leg.guard_d'], ['╾', 'sp.leg.thin', 'sp.leg.thin_d'], ['▢', 'sp.leg.district', 'sp.leg.district_d'], ['?', 'sp.leg.unknown', 'sp.leg.unknown_d'], ['+N', 'sp.leg.more', 'sp.leg.more_d'], ['◆', 'sp2.help.g_unique', 'sp2.help.g_unique_d'], ['✕', 'sp2.help.g_lost', 'sp2.help.g_lost_d']]

export function SpHelp({ me }: PageProps) {
  const lang = useLang()
  return (
    <div className="sp-page">
      <PageHead kicker={t('sp2.help.kicker')} title={t('help.title')} sub={t('g.help.what')} />
      <HelpTopics perms={me.perms} Panel={SpPanel}>
      <SpPanel title={t('rel.title')} sub={t('rel.sub', { b: MG_BUILD, c: MG_COMMIT })}>
        <div className="sp-stack">{RELEASES.map((r, i) => (
          <details key={r.v} open={i === 0}><summary><b>{r.v}</b> · {r.name[lang]} · {r.date}</summary>
            <ul>{r.items.map((x) => <li key={x.en}>{x[lang]}</li>)}</ul></details>))}</div>
      </SpPanel>
      </HelpTopics>
      <div className="sp-cols">
        <SpPanel title={t('sp2.help.metro')} sub={t('sp2.help.metro_sub')} className="sp-c7">
          <div className="sp-glyphs">{METRO.map(([g, k, d]) => <div key={k}><span>{g}</span><span><b>{t(k)}</b> — {t(d)}</span></div>)}</div>
          <h3 className="sp-h3">{t('sp2.help.signs')}</h3>
          {(['trust', 'path', 'state', 'guards', 'signal'] as GlyphGroup[]).map((g) => (
            <div key={g}><h4>{GROUP_TITLES[g][lang]}</h4><div className="sp-glyphs">{Object.entries(GLYPHS).filter(([, d]) => d.group === g).map(([id, d]) => <div key={id}><Glyph id={id} /><span>{d[lang]}</span></div>)}</div></div>))}
        </SpPanel>
        <SpPanel title={t('sp2.help.keys')} className="sp-c5">
          <div className="sp-keys">{KEYS.map(([ks, k]) => <div key={k}>{ks.map((x) => <kbd key={x}>{x}</kbd>)}<span>{t(k)}</span></div>)}</div>
          <h3 className="sp-h3">{t('sp2.help.time')}</h3>
          <p>{t('sp2.help.time_d')}</p>
          <Link to="/start" className="sp-btn sp-btn--go">{t('nav.wizard')} →</Link>
        </SpPanel>
      </div>
    </div>
  )
}
