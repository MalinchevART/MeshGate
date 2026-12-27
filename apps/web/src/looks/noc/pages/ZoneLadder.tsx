/* Етап 3 — стълбата 0–7 действа: фабрични филтри по ниво (зона) и познати канали.
 * Всяко ниво започва в НАБЛЮДЕНИЕ. „Спира наистина“ — само администратор и чак след 24 ч,
 * с преглед „Ще смениш наблюдение → спира: за 24 ч щеше да спре N пакета“. */
import { useState } from 'react'
import { api } from '../../../api'
import { useToast } from '../../../components/ui'
import { liveStore, useLive } from '../../../core/live'
import { can } from '../../../core/perms'
import { navigate } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { HelpQ } from '../../_shared/help'
import { Card } from '../kit'
import { ago, num } from '../viz'
import { ActIcon, Status, VerdictBadge } from './PointFilters'

type LRule = { id: string; key: string; tpl: string; variant: 'gw' | 'br' | 'lb' | 'air'; name: string; action: string; mode: string; enabled: boolean
  last_24h: Record<string, number>; last_hit_at: string | null; created_at: string }
export type Level = { level: number; band: string; name: string; mode: 'dry_run' | 'enforce'; enabled: boolean; watch_since: string
  enforce_from: string; can_enforce: boolean; updated_by: string | null; templates: { key: string; action: string }[]
  rate_per_min: number | null; members: { gateway: number; remote_bridge: number; local_bridge: number; excluded: number }
  rules: LRule[]; last_24h: Record<string, number> }
export type Levels = { levels: Level[]; known_channels: number; watch_min_h: number }
type Known = { known: { channel: string; source: 'auto' | 'manual'; added_by: string | null; added_at: string; packets_24h: number }[]
  unknown_24h: { channel: string; packets_24h: number; gateways: number; last: string }[] }

export const ZL = '/v1/zone-levels'
export const KC = '/v1/known-channels'

/** Малкият надпис в стъпалото: режимът на фабричните правила и колко щяха да спрат. */
export function RungMode({ z }: { z?: Level }) {
  if (!z) return null
  if (z.templates.length === 0) return <small className="pt-rmode pt-rmode--none">{t('fz.r_none')}</small>
  const st = !z.enabled ? 'off' : z.mode === 'enforce' ? 'enforce' : 'watch'
  const n = st === 'enforce' ? z.last_24h.deny ?? 0 : z.last_24h.would_deny ?? 0
  return <small className={`pt-rmode pt-rmode--${st}`}>{t(`pf.st.${st}`)}{st !== 'off' && n ? ` · ${num(n)}` : ''}</small>
}

function ruleLine(r: LRule, rate: number | null) {
  return `${t(`fz.tpl.${r.tpl}`, { n: rate ?? '' })} · ${t(`fz.v.${r.variant}`)}`
}

function verdictOf(r: LRule) {
  const n = Object.entries(r.last_24h).filter(([k]) => k !== 'tag').reduce((a, [, v]) => a + v, 0)
  const age = (Date.now() - new Date(r.created_at).getTime()) / 1000
  const v = n > 0 ? 'hits' : age < 3600 ? 'learning' : 'no_hits'
  return { verdict: v as 'hits' | 'learning' | 'no_hits', hits_24h: n, age_s: age, last_hit_at: r.last_hit_at, learn_left_s: Math.max(0, 3600 - age) }
}

export function LevelPanel({ z, me, watchH, color }: { z: Level; me: PageProps['me']; watchH: number; color: string }) {
  useLang()
  const toast = useToast()
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState(false)
  const isAdmin = can(me.perms, 'zones', 'configure')
  const wouldStop = z.last_24h.would_deny ?? 0
  const passed = z.last_24h.pass ?? 0
  async function set(body: object, ok: string) {
    setBusy(true)
    try { await api(`${ZL}/${z.level}`, { method: 'POST', body: JSON.stringify(body) }); toast.push('success', ok); setConfirm(false); await liveStore.refresh(ZL); await liveStore.refresh('/v1/endpoints') }
    catch (e: any) { toast.push('danger', e.message.replace(/^watch_first: /, '')) } finally { setBusy(false) }
  }
  const members = z.members.gateway + z.members.remote_bridge
  return (
    <div className="fz-panel" style={{ ['--lc' as any]: color }}>
      <div className="fz-panel__head">
        <b className="fz-lv">{z.level}</b>
        <span><strong>{t(`pt.lv.${z.level}`)}</strong><small>{t(`fz.band.${z.band}`)}</small></span>
        {z.templates.length > 0 && <Status s={z.enabled ? z.mode : 'off'} />}
        <span className="noc-sp" />
        <button type="button" className="noc-act" onClick={() => navigate('/points', { replace: true, keepScroll: true })}>{t('fz.close')}</button>
      </div>
      <div className="fz-facts">
        <span>{t('fz.members', { g: num(z.members.gateway), b: num(z.members.remote_bridge) })}<HelpQ text={t('fz.members_h')} /></span>
        {z.members.local_bridge > 0 && <span className="pf-muted">{t('fz.members_local', { n: z.members.local_bridge })}</span>}
        {z.members.excluded > 0 && <span className="pf-muted">{t('fz.members_excl', { n: z.members.excluded })}</span>}
        {z.templates.length > 0 && <span>{t('fz.watch_since', { a: ago(z.watch_since) })}<HelpQ text={t('fz.watch_h', { h: watchH })} /></span>}
      </div>
      {z.templates.length === 0 ? <div className="noc-empty">{t('fz.inside_none')}</div> : (
        <>
          <div className="fz-tpls">
            {z.templates.map((tp) => (
              <div key={tp.key} className="fz-tpl">
                <ActIcon a={tp.action} size={40} />
                <span><strong>{t(`fz.tpl.${tp.key}`, { n: z.rate_per_min ?? '' })}</strong><small>{t(`fz.tpl.${tp.key}_d`)}</small></span>
              </div>))}
          </div>
          {members === 0 ? <div className="noc-empty">{t('fz.no_members')}</div> : z.rules.length === 0 ? <div className="noc-empty">{t('fz.no_rules')}</div> : (
            <table className="noc-table fz-rules">
              <thead><tr>
                <th>{t('fz.col.rule')}<HelpQ text={t('fz.colh.rule')} /></th>
                <th>{t('fz.col.state')}<HelpQ text={t('fz.colh.state')} /></th>
                <th>{t('fz.col.match')}<HelpQ text={t('pf.v_h')} /></th>
                <th className="r">{t('fz.col.would')}<HelpQ text={t('fz.colh.would')} /></th>
                <th className="r">{t('fz.col.stopped')}<HelpQ text={t('fz.colh.stopped')} /></th>
                <th className="r">{t('fz.col.pass')}<HelpQ text={t('fz.colh.pass')} /></th>
              </tr></thead>
              <tbody>{z.rules.map((r) => (
                <tr key={r.id}>
                  <td><span className="fz-rname"><ActIcon a={r.action} size={28} />{ruleLine(r, z.rate_per_min)}</span></td>
                  <td><Status s={r.enabled ? r.mode : 'off'} /></td>
                  <td><VerdictBadge v={verdictOf(r)} /></td>
                  <td className="r">{num(r.last_24h.would_deny ?? 0)}</td>
                  <td className="r">{num(r.last_24h.deny ?? 0)}</td>
                  <td className="r">{num(r.last_24h.pass ?? 0)}</td>
                </tr>))}</tbody>
            </table>
          )}
          {confirm && (
            <div className="pt-preview fz-confirm">
              <b>{t('fz.c_title', { l: z.level })}</b>
              <span>{t('fz.c_body', { w: num(wouldStop), p: num(passed) })}</span>
              {wouldStop > 0 && passed > 0 && wouldStop / (wouldStop + passed) > 0.3 && <span className="pt-warn">⚠ {t('fz.c_warn_big')}</span>}
              <span>{t('fz.c_back')}</span>
              <div className="pt-actions">
                <button type="button" className="noc-act noc-act--danger" disabled={busy} onClick={() => void set({ mode: 'enforce' }, t('fz.enforce_done', { l: z.level }))}>{t('fz.c_yes')}</button>
                <button type="button" className="noc-act" onClick={() => setConfirm(false)}>{t('pf.cancel')}</button>
              </div>
            </div>
          )}
          {isAdmin ? (
            <div className="pt-actions">
              {z.enabled && z.mode === 'dry_run' && !confirm && (
                <button type="button" className="noc-act noc-act--primary" disabled={busy || !z.can_enforce} onClick={() => setConfirm(true)}
                  title={z.can_enforce ? '' : t('fz.enforce_wait', { a: new Date(z.enforce_from).toLocaleString() })}>
                  {t('fz.enforce')}</button>)}
              {z.enabled && z.mode === 'dry_run' && !z.can_enforce && <span className="pf-muted">{t('fz.enforce_wait', { a: new Date(z.enforce_from).toLocaleString() })}</span>}
              {z.mode === 'enforce' && <button type="button" className="noc-act" disabled={busy} onClick={() => void set({ mode: 'dry_run' }, t('fz.watch_done'))}>{t('fz.back_watch')}</button>}
              {z.enabled
                ? <button type="button" className="noc-act" disabled={busy} onClick={() => void set({ enabled: false }, t('fz.off_done'))}>{t('fz.off')}</button>
                : <button type="button" className="noc-act" disabled={busy} onClick={() => void set({ enabled: true }, t('fz.on_done'))}>{t('fz.on')}</button>}
              <HelpQ text={t('fz.actions_h')} />
            </div>
          ) : <div className="pf-muted">{t('fz.admin_only')}</div>}
        </>
      )}
    </div>
  )
}
