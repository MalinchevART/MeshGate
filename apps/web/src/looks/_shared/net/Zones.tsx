/* Зони: правилото между две области — три бутона, канали, „Кога важи“ и „Какво ще стане“; матрицата с думи е на облика. */
import { useEffect, useState } from 'react'
import { api } from '../../../api'
import WhenSelect, { whenText } from '../../../components/WhenSelect'
import { useLive } from '../../../core/live'
import { t, useLang } from '../../../i18n'
import { useConfirm, useDo } from '../admin/common'
import { n0 } from './parts'

export interface ZCell { src_zone: string; dst_zone: string; action: string; params?: { allow_channels?: string[] }; active?: string | null; note?: string | null; is_default: boolean; updated_by?: string | null }
export interface ZPolicy { actions: string[]; zones: string[]; defaults?: { src_zone: string; dst_zone: string; action: string }[]; cells: ZCell[] }
export const ZACT = ['allow', 'monitor', 'deny'] as const
export const SRC = ['internal', 'own', 'external', 'quarantine', 'iot', 'ha', 'bridge:*'], DST = ['own', 'internal', 'external', 'air', 'bridge:*', 'ha', 'iot']
export const cellOf = (p: ZPolicy | undefined, a: string, b: string) => p?.cells.find((c) => c.src_zone === a && c.dst_zone === b)
export const actColor = (a?: string) => (a === 'deny' ? 'var(--status-danger)' : a === 'monitor' ? 'var(--status-warning)' : a === 'allow' ? 'var(--status-success)' : 'var(--text-muted)')

export function RuleEditor({ p, src, dst, name, canEdit, refresh, onClose }: { p: ZPolicy; src: string; dst: string; name: (z: string) => string; canEdit: boolean; refresh: () => void; onClose: () => void }) {
  useLang()
  const run = useDo()
  const { ask, dialog } = useConfirm()
  const c = cellOf(p, src, dst)
  const im = useLive<{ total: number; allow: number; deny: number; monitor: number }>(`/v1/net/zone-impact?src=${encodeURIComponent(src)}&dst=${encodeURIComponent(dst)}`)
  const ch = useLive<{ channel: string }[]>('/v1/net/channels')
  const [act, setAct] = useState<string>(c?.action ?? 'allow'), [chs, setChs] = useState<string[]>(c?.params?.allow_channels ?? []), [when, setWhen] = useState<string>(c?.active ?? ''), [wo, setWo] = useState(false)
  useEffect(() => { setAct(c?.action ?? 'allow'); setChs(c?.params?.allow_channels ?? []); setWhen(c?.active ?? '') }, [src, dst, c?.action, c?.active, JSON.stringify(c?.params ?? {})]) // eslint-disable-line react-hooks/exhaustive-deps
  const fab = p.defaults?.find((d) => d.src_zone === src && d.dst_zone === dst)
  const changed = act !== (c?.action ?? 'allow') || when !== (c?.active ?? '') || chs.join() !== (c?.params?.allow_channels ?? []).join() || !c
  const n = im.data?.total ?? 0
  const put = async (cell: object) => { if (await run(() => api('/v1/zones/policy', { method: 'PUT', body: JSON.stringify({ cells: [{ src_zone: src, dst_zone: dst, ...cell }] }) }), t('ui.saved'))) refresh() }
  const save = async () => { if (act === 'allow' && (c?.action === 'deny' || fab?.action === 'deny') && !(await ask(t('nt.zn.open_ask', { a: name(src), b: name(dst) })))) return; await put({ action: act, active: when, params: { allow_channels: act === 'allow' ? [] : chs } }) }
  return (
    <div className="nt nt-box" id="zone-rule">
      <div className="nt-row"><b style={{ fontSize: 20 }}>{name(src)} → {name(dst)}</b>{!c && <span className="nt-tag">{t('nt.zn.norule')}</span>}{c?.updated_by && !c.is_default && <span className="nt-dim">{c.updated_by}</span>}<span className="nt-sp" /><button type="button" className="nt-btn" onClick={onClose}>{t('nt.close')}</button></div>
      {c?.note && <span className="nt-dim">{c.note}</span>}
      <div className="nt-row" role="radiogroup" aria-label={t('noc.guards.mode')}>{ZACT.map((a) => <button key={a} type="button" role="radio" aria-checked={act === a} disabled={!canEdit} className={`nt-btn${act === a ? ' on' : ''}`} style={{ borderColor: actColor(a) }} onClick={() => setAct(a)}>{t(`nt.zn.a.${a}`)}</button>)}</div>
      {act !== 'allow' && <div className="nt-lab">{t('nt.zn.but')}<div className="nt-row">{chs.map((x) => <button key={x} type="button" className="nt-tag" disabled={!canEdit} onClick={() => setChs(chs.filter((y) => y !== x))}>#{x} ✕</button>)}{canEdit && <select className="nt-in" value="" onChange={(e) => e.target.value && setChs([...chs, e.target.value])}><option value="">+ {t('noc.channel')}</option>{(ch.data ?? []).filter((x) => !chs.includes(x.channel)).map((x) => <option key={x.channel} value={x.channel}>#{x.channel}</option>)}</select>}</div></div>}
      <div className="nt-row"><button type="button" className={`nt-btn${when ? ' on' : ''}`} disabled={!canEdit} aria-expanded={wo} onClick={() => setWo(!wo)}>🕒 {t('fm.when_label')} {whenText(when)}</button></div>
      {wo && <WhenSelect value={when} onSave={(v) => { setWhen(v); setWo(false) }} onClose={() => setWo(false)} />}
      <div className="nt-box"><b>{t('nt.lk.will')}</b><span>{n === 0 ? t('nt.zn.will0') : t(`nt.zn.will.${act}`, { n: n0(n) })}{act !== 'allow' && chs.length > 0 ? ` ${t('nt.zn.will_but', { c: chs.join(', ') })}` : ''}</span></div>
      {canEdit && <div className="nt-row"><button type="button" className="nt-btn nt-btn--go" disabled={!changed} onClick={() => void save()}>{t('ui.save')}</button>{fab && !c?.is_default && <button type="button" className="nt-btn" onClick={() => void put({ delete: true })}>{t('nt.zn.back', { a: t(`nt.zn.a.${fab.action}`) })}</button>}{!fab && c && <button type="button" className="nt-btn" onClick={() => void put({ delete: true })}>{t('nt.zn.drop')}</button>}</div>}{dialog}
    </div>)
}
