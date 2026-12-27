/* Точки в Метро: „Линията на доверието“ (нивата са спирки) и под нея пероните — кой стои на избраната спирка. „Списък“ е таблицата с избор на няколко.
 * Функциите са същите като в NOC; картата на една точка е общата, с линията отгоре. */
import { useEffect, useMemo, useState } from 'react'
import { AdvicePanel } from '../../../components/Advisor'
import { VizSwitch } from '../../../components/kit'
import { useLive } from '../../../core/live'
import type { MonNet } from '../../../core/mon'
import { can } from '../../../core/perms'
import { Link, navigate, useRoute } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { NocPoint, isPointAdvice, levelColor, runAdvice, usePointsGuide } from '../../noc/pages/Points'
import type { Endpoint } from '../../noc/pages/Points'
import { LearningCard } from '../../noc/pages/Learning'
import { LocalBridgeNew } from '../../noc/pages/LocalBridge'
import { LevelPanel, ZL } from '../../noc/pages/ZoneLadder'
import type { Levels } from '../../noc/pages/ZoneLadder'
import { NewAccount } from '../../_shared/net/Accounts'
import { ChannelPick, Enters, LevelImpact, PointList, SHELVES, isDevice, shelfOf } from '../../_shared/net/Points'
import type { LP } from '../../_shared/net/Points'
import { OwnerTag, UpDown } from '../../_shared/net/parts'
import { ago } from '../../_shared/pano/util'
import { Empty, PageHead, SpPanel, num } from '../kit'
import TrustLine, { trustTone } from '../TrustLine'

type ListData = { summary: { total: number; live: number; own_account: number; by_level: Record<string, number> }; endpoints: Endpoint[] }

function Platforms({ eps, level, text }: { eps: Endpoint[]; level: number | null; text: string }) {
  const L = useLive<{ points: LP[] }>('/v1/learning', { interval: 30_000 }), N = useLive<MonNet>('/v1/monitoring/network', { interval: 30_000 })
  const lm = useMemo(() => new Map((L.data?.points ?? []).map((p) => [p.id, p])), [L.data])
  const up = useMemo(() => new Map((N.data?.nodes ?? []).filter((n) => n.g).map((n) => [n.id, n.g!.health !== 'down' && n.g!.health !== 'gone'])), [N.data])
  const [all, setAll] = useState<Record<string, boolean>>({}), s = text.trim().toLowerCase()
  const V = eps.filter((e) => isDevice(e) && (level == null || e.trust_level === level) && (!s || (e.name ?? '').toLowerCase().includes(s) || e.ref_id.toLowerCase().includes(s)))
  if (!V.length) return <Empty>{t('pt.empty')}</Empty>
  return <>{SHELVES.map((k) => {
    const live = (e: Endpoint) => up.get(e.ref_id.toLowerCase()) ?? e.live
    const G = V.filter((e) => shelfOf(e) === k).sort((a, b) => Number(!!live(b)) - Number(!!live(a)) || (b.packets_24h ?? 0) - (a.packets_24h ?? 0)), cap = all[k] || s ? G.length : 12
    if (!G.length) return null
    return (
      <section key={k} className="pf-l"><h3><i />{t(`nt.pt.g.${k}`)} <b>{G.length}</b></h3>
        <div className="pf-g">{G.slice(0, cap).map((e) => (
          <Link key={e.id} to={`/points/${e.id}`} className={`pf-t tl--${trustTone(e.trust_level)}`}>
            <span className="pf-t__n"><b>{e.name ?? e.ref_id}</b>{live(e) == null ? <span className="sp-dim">{t('pt.st.unknown')}</span> : <UpDown up={!!live(e)} dim={live(e) || !e.last_seen ? undefined : ago(e.last_seen)} />}</span>
            <span className="pf-t__r"><em>{e.trust_level}</em>{t(`pt.lv.${e.trust_level}`)}<OwnerTag o={e.owner ?? (k === 'suite' || e.zone === 'own' ? 'mine' : null)} /></span>
            <span className="pf-t__r"><span>{t('nt.pt.enters')}: <Enters e={e} l={lm.get(e.id)} /></span><span className="sp-dim">{e.packets_24h != null ? t('tl.pk', { n: num(e.packets_24h) }) : ''}</span></span>
          </Link>))}</div>
        {G.length > cap && <button type="button" className="sp-btn sp-btn--sm" onClick={() => setAll({ ...all, [k]: true })}>{t('nt.gw.more', { n: G.length - cap })}</button>}
      </section>)
  })}</>
}

export function SpPoints({ me }: PageProps) {
  useLang()
  const q = useLive<ListData>('/v1/endpoints', { interval: 20_000 }), zq = useLive<Levels>(ZL, { interval: 30_000 })
  const { query } = useRoute(), lvq = Number(query.get('level')), lv = lvq >= 1 && lvq <= 7 ? lvq : null, addP = query.get('add')
  const setLv = (x: number | null) => navigate(x == null ? '/points' : `/points?level=${x}`, { replace: true, keepScroll: true })
  const canAdd = can(me.perms, 'accounts', 'configure')
  const [text, setText] = useState(''), [add, setAdd] = useState<'gw' | 'lb' | null>(addP && canAdd ? 'lb' : null), [terms, setTerms] = useState(query.get('learn') != null || location.hash === '#learn')
  useEffect(() => { if (addP && canAdd) setAdd('lb') }, [addP, canAdd])
  const guide = usePointsGuide()
  const sm = q.data?.summary, z = lv != null ? zq.data?.levels.find((x) => x.level === lv) : undefined
  return (
    <div className="sp-page">
      <PageHead kicker={t('tl.kicker')} title={<>{t('pt.title')} {guide.button}</>} sub={sm ? t('nt.pt.sum', { n: sm.total, l: sm.live, o: sm.own_account }) : t('pt.sub')}
        actions={<>{canAdd && <><button type="button" className="sp-btn sp-btn--go" aria-expanded={add === 'gw'} onClick={() => setAdd(add === 'gw' ? null : 'gw')}>+ {t('noc.gateway')}</button><Link to="/bridges?add=1" className="sp-btn">+ Bridge</Link><button type="button" className="sp-btn" aria-expanded={add === 'lb'} onClick={() => setAdd(add === 'lb' ? null : 'lb')}>{t('lb.new_btn')}</button></>}</>} />
      {q.error && !q.data && <Empty>{q.error.message}</Empty>}
      {guide.panel}
      {add === 'lb' && <LocalBridgeNew key={addP ?? ''} product0={addP ?? undefined} onClose={() => { setAdd(null); void q.refresh() }} />}
      {add === 'gw' && <SpPanel title={t('nt.acc.new')} sub={t('nt.pt.new_sub')}><NewAccount onDone={() => { setAdd(null); void q.refresh() }} /></SpPanel>}
      <SpPanel title={t('tl.title')} sub={t('tl.sub')}><TrustLine counts={sm?.by_level} levels={zq.data?.levels} sel={lv} onSel={setLv} />
        {z && <><LevelPanel z={z} me={me} watchH={zq.data?.watch_min_h ?? 24} color={levelColor(z.level)} /><LevelImpact level={z.level} /></>}</SpPanel>
      <SpPanel title={lv ? t('tl.at', { l: `${lv} · ${t(`pt.lv.${lv}`)}` }) : t('tl.all')} hint={t('pt.list_hint')} actions={lv ? <button type="button" className="sp-btn sp-btn--sm" onClick={() => setLv(null)}>{t('tl.every')} ✕</button> : undefined}>
        {!q.data ? <Empty>{t('sp.time.loading')}</Empty> : <VizSwitch id="sp-points" defaultView="platform" views={[
          { id: 'platform', label: t('tl.v_platform'), render: () => <div className="pf"><input className="nt-in" type="search" value={text} placeholder={t('pt.search')} aria-label={t('pt.search')} onChange={(e) => setText(e.target.value)} /><Platforms eps={q.data!.endpoints} level={lv} text={text} /></div> },
          { id: 'list', label: t('tl.v_list'), render: () => <PointList me={me} eps={q.data!.endpoints} level={lv} text={text} onText={setText} /> },
        ]} />}</SpPanel>
      <div className="sp-cols">
        <SpPanel className="sp-c6" title={t('pt.adv.title')} sub={t('pt.adv.sub')} hint={t('pt.adv.hint')} actions={can(me.perms, 'dashboard', 'configure') ? <button type="button" className="sp-btn sp-btn--sm" onClick={() => void runAdvice()}>{t('pt.adv.run')}</button> : undefined}><AdvicePanel me={me} max={6} only={isPointAdvice} empty={t('pt.adv.none')} footer={t('pt.adv.footer')} /></SpPanel>
        <SpPanel className="sp-c6" id="known" title={t('nt.ch.title')} sub={t('nt.ch.sub')}><ChannelPick me={me} /></SpPanel>
      </div>
      {can(me.perms, 'zones', 'view') && <SpPanel title={t('nt.pt.terms')} sub={t('nt.pt.terms_sub')} actions={<button type="button" className="sp-btn sp-btn--sm" aria-expanded={terms} onClick={() => setTerms(!terms)}>{t(terms ? 'nt.hide' : 'nt.show')}</button>}>{terms && <LearningCard me={me} />}</SpPanel>}
    </div>)
}

export const SpPoint = (p: PageProps) => <NocPoint {...p} top={(lv) => <SpPanel title={t('tl.title')}><TrustLine at={lv} /></SpPanel>} />
