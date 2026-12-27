/* Етап 5 — филтър в ЯДРОТО: „спри канал X от гейт/възел Y, в посока“ (случаят Турну-Мъгуреле).
 * За трафик, който вече е влязъл: спира само един канал от един източник — останалият му
 * трафик продължава. Два клика от картата на гейта: СТОП до канала → „Спри“.
 * Нов филтър винаги започва в НАБЛЮДЕНИЕ (брои, не спира); наистина — само администратор. */
import { useEffect, useState } from 'react'
import { api } from '../../../api'
import { EntityChip } from '../../../components/kit'
import { useToast } from '../../../components/ui'
import { entityColor } from '../../../core/colors'
import { liveStore, useLive } from '../../../core/live'
import { can } from '../../../core/perms'
import { navigate } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { HelpQ } from '../../_shared/help'
import { Card } from '../kit'
import { num } from '../viz'
import { ActIcon, Status, VerdictBadge } from './PointFilters'

type Src = { kind: 'gateway' | 'node'; id: string; name?: string | null }
type CRule = { id: string; name: string; status: string; stage: string; source: Src; channels: string[]; to: string; to_label: string | null
  last_24h: Record<string, number>; verdict: 'hits' | 'no_hits' | 'learning'; hits_24h: number; age_s: number; last_hit_at: string | null; learn_left_s: number }
type CList = { rules: CRule[]; bar: { on: number; watch: number; enforce: number; off: number } }
type Prev = { would_stop_24h: number; unique_loss_24h: number; source_total_24h: number; keeps_24h: number; note: string | null }


export const CF = '/v1/core-filters'

function useTargets() {
  return useLive<{ bridges: { id: string; name: string; enabled: boolean }[]; air?: { id: string; name: string | null }[] }>(`${CF}/targets`, { interval: 120_000 })
}

/** Вторият клик: преглед „какво ще спре / какво продължава“, посока, режим → „Спри“. */
export function CoreStop({ src, channel, me, onDone, onCancel }: { src: Src; channel: string; me: PageProps['me']; onDone: () => void; onCancel: () => void }) {
  useLang()
  const toast = useToast()
  const tg = useTargets()
  const [to, setTo] = useState('all')
  const [mode, setMode] = useState('dry_run')
  const [prev, setPrev] = useState<Prev | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const isAdmin = can(me.perms, 'filters', 'configure')
  const body = JSON.stringify({ src_kind: src.kind, src: src.id, channels: [channel], to, mode })
  useEffect(() => {
    let off = false
    setErr(null)
    api<Prev>(`${CF}/preview`, { method: 'POST', body }).then((p) => { if (!off) setPrev(p) }).catch((e) => { if (!off) { setPrev(null); setErr(e.message) } })
    return () => { off = true }
  }, [to, src.id, channel])   // eslint-disable-line react-hooks/exhaustive-deps
  async function save() {
    setBusy(true)
    try {
      await api(CF, { method: 'POST', body })
      toast.push('success', t(mode === 'enforce' ? 'cf.saved_enforce' : 'cf.saved_watch', { c: channel }))
      await liveStore.refresh(CF)
      onDone()
    } catch (e: any) { setErr(e.message) } finally { setBusy(false) }
  }
  const who = src.name || src.id
  return (
    <div className="cf-stop">
      <div className="cf-stop__head"><ActIcon a="deny" size={40} />
        <b>{t('cf.stop_title', { c: channel, s: who })}</b><HelpQ text={t('cf.stop_h')} /></div>
      <div className="cf-stop__nums">
        {err ? <span className="pt-warn">{err.replace(/^(validation_failed|exists|not_yet): /, '')}</span>
          : !prev ? <span>…</span>
          : <>
              <span className="cf-n cf-n--stop">{t('cf.p_stop', { n: num(prev.would_stop_24h) })}<HelpQ text={t('cf.p_stop_h')} /></span>
              <span className="cf-n cf-n--keep">{t('cf.p_keep', { n: num(prev.keeps_24h) })}<HelpQ text={t('cf.p_keep_h')} /></span>
              {prev.unique_loss_24h > 0 && <span className="cf-n">{t('cf.p_unique', { n: num(prev.unique_loss_24h) })}<HelpQ text={t('cf.p_unique_h')} /></span>}
              {prev.note === 'bridge_estimate' && <span className="pf-muted">{t('cf.p_bridge_note')}</span>}
              {prev.note === 'air_estimate' && <span className="pf-muted">{t('cf.p_air_note')}</span>}
            </>}
      </div>
      <div className="pf-row">
        <span className="pf-lbl">{t('cf.to')}<HelpQ text={t(src.kind === 'node' ? 'cf.to_h_node' : 'cf.to_h')} /></span>
        <select className="pf-in" value={to} onChange={(e) => setTo(e.target.value)}>
          <option value="all">{t('cf.to_all')}</option>
          {src.kind === 'gateway' && (tg.data?.bridges ?? []).map((b) => <option key={b.id} value={`bridge:${b.id}`}>{t('cf.to_bridge', { b: b.name })}</option>)}
          {(tg.data?.air ?? []).map((g) => <option key={g.id} value={`air:${g.id}`}>{t('cf.to_air', { g: g.name || g.id })}</option>)}
        </select>
      </div>
      <div className="pf-modes">
        <button type="button" className={`pf-mode pf-mode--watch ${mode === 'dry_run' ? 'on' : ''}`} onClick={() => setMode('dry_run')}>
          <span aria-hidden>👁</span><span><strong>{t('pf.m.watch')}</strong><small>{t('pf.m.watch_s')}</small></span></button>
        <button type="button" className={`pf-mode pf-mode--enforce ${mode === 'enforce' ? 'on' : ''}`} disabled={!isAdmin} title={isAdmin ? '' : t('pf.m.admin_only')} onClick={() => setMode('enforce')}>
          <ActIcon a="deny" size={30} /><span><strong>{t('pf.m.enforce')}</strong><small>{t('pf.m.enforce_s')}</small></span></button>
      </div>
      <div className="pt-actions">
        <button type="button" className="noc-act noc-act--danger cf-go" disabled={busy || !!err} onClick={() => void save()}>{t('cf.go', { c: channel })}</button>
        <button type="button" className="noc-act" onClick={onCancel}>{t('pf.cancel')}</button>
      </div>
    </div>
  )
}

/** Картата на гейта: каналите за 24 ч, до всеки — СТОП (първият клик). */
export function GatewayChannels({ gw, name, channels, me }: { gw: string; name?: string | null; channels: { channel: string; packets: number }[]; me: PageProps['me'] }) {
  useLang()
  const q = useLive<CList>(`${CF}?gateway=${encodeURIComponent(gw)}`, { interval: 30_000 })
  const [open, setOpen] = useState<string | null>(null)
  const canOp = can(me.perms, 'filters', 'operate')
  const maxCh = Math.max(1, ...channels.map((c) => c.packets))
  const stopped = (ch: string) => (q.data?.rules ?? []).filter((r) => r.status !== 'off' && r.channels.includes(ch))
  return (
    <Card title={t('pt.ch.title')} hint={t('cf.ch_hint')} sub={t('cf.ch_sub')}>
      {channels.length === 0 ? <div className="noc-empty">{t('pt.no_traffic')}</div> : (
        <div className="cf-chs">{channels.map((c) => {
          const st = stopped(c.channel)
          return (
            <div key={c.channel} className="cf-ch">
              <div className="cf-ch__row">
                <button type="button" className="pt-bar" onClick={() => navigate(`/packets?channel=${encodeURIComponent(c.channel)}`)}
                  style={{ ['--c' as any]: entityColor('channel', c.channel) }}>
                  <span>{c.channel}</span><i style={{ width: `${(100 * c.packets) / maxCh}%` }} /><b>{num(c.packets)}</b>
                </button>
                {st.map((r) => <span key={r.id} className="cf-tag" title={r.name}><Status s={r.status} />{r.to === 'all' ? t('cf.tag_core') : r.to.startsWith('air:') ? (r.to_label ?? '?') : t('cf.tag_bridge', { b: r.to_label ?? '?' })}</span>)}
                {canOp && <button type="button" className={`cf-stopbtn ${open === c.channel ? 'on' : ''}`} onClick={() => setOpen(open === c.channel ? null : c.channel)}
                  title={t('cf.stop_btn_h', { c: c.channel })} aria-label={t('cf.stop_btn_h', { c: c.channel })}><ActIcon a="deny" size={30} /></button>}
              </div>
              {open === c.channel && <CoreStop src={{ kind: 'gateway', id: gw, name }} channel={c.channel} me={me}
                onCancel={() => setOpen(null)} onDone={() => { setOpen(null); void q.refresh() }} />}
            </div>
          )
        })}</div>
      )}
      {canOp && channels.length > 0 && <div className="pf-muted cf-foot">{t('cf.ch_foot')}</div>}
    </Card>
  )
}

/** Всички филтри в ядрото + „Спри канал от гейт или възел“ (и от предложението). */
