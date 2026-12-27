/* №10: оценка 0–100 на гейт/мост — цветна значка; при посочване показва от какво е съставена.
 * Данните идват готови от API-то (почасово смятани): score + score_info.parts. */
import { Tip } from './kit'
import { fmtDateTime, t, useLang } from '../i18n'
import { useLive } from '../core/live'

export type ScorePart = { key: string; value: number | null; score: number | null; weight: number; contrib?: number }
export type ScoreInfo = { parts: ScorePart[]; computed_at: string; packets: number; window_h: number; min_packets: number }
export type Scored = { score?: number | null; score_info?: ScoreInfo | null }

export const scoreColor = (s: number | null | undefined) =>
  s == null ? 'var(--text-muted)' : s >= 70 ? 'var(--status-success)' : s >= 40 ? 'var(--status-warning)' : 'var(--status-danger)'

function partValue(p: ScorePart): string {
  if (p.value == null) return '—'
  switch (p.key) {
    case 'uniqueness': case 'duplicates': return `${Math.round(p.value * 100)}%`
    case 'first_pct': return `${p.value}%`
    case 'latency': return `${Math.round(p.value)} ms`
    default: return String(p.value)
  }
}

export function ScoreBreakdown({ info, score }: { info: ScoreInfo | null | undefined; score: number | null | undefined }) {
  useLang()
  if (!info) return <div>{t('gws.none', { n: 30 })}</div>
  return (
    <div style={{ minWidth: 240 }}>
      <div><b>{t('gws.title', { s: score ?? '—' })}</b></div>
      {score == null && <div>{t('gws.none', { n: info.min_packets })}</div>}
      <table style={{ borderCollapse: 'collapse', marginTop: 4 }}>
        <tbody>
          {info.parts.map((p) => (
            <tr key={p.key} style={{ opacity: p.score == null ? 0.55 : 1 }}>
              <td style={{ paddingRight: 10 }}>{t(`gws.part.${p.key}`)}</td>
              <td style={{ paddingRight: 10, textAlign: 'right' }}>{partValue(p)}</td>
              <td style={{ paddingRight: 10, textAlign: 'right', color: scoreColor(p.score) }}>{p.score == null ? '—' : Math.round(p.score)}</td>
              <td style={{ textAlign: 'right' }}>{p.weight}%</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div style={{ marginTop: 4, opacity: 0.75 }}>{t('gws.computed', { at: fmtDateTime(info.computed_at), h: info.window_h })}</div>
    </div>
  )
}

/** Значката: число 0–100 (или „—“) с цветен ръб; посочване = разбивка по съставки. */
export function GwScore({ score, info, className }: { score?: number | null; info?: ScoreInfo | null; className?: string }) {
  useLang()
  const c = scoreColor(score)
  return (
    <Tip content={<ScoreBreakdown info={info} score={score} />}>
      <span className={className} tabIndex={0} aria-label={t('gws.title', { s: score ?? '—' })}
            style={{ display: 'inline-block', minWidth: 44, textAlign: 'center', padding: '1px 8px', borderRadius: 999, fontWeight: 700, fontSize: 'var(--fs-16, 16px)', border: `2px solid ${c}`, color: c }}>
        {score ?? '—'}
      </span>
    </Tip>
  )
}

type ScoresResp = { scores: ({ type: string; id: string } & Scored)[] }
/** Всички готови оценки (гейтове и мостове) по id — за страници, които не ползват матрицата. */
export function useGwScores(): Record<string, Scored> {
  const r = useLive<ScoresResp>('/v1/gateways/scores', { interval: 60_000 })
  const out: Record<string, Scored> = {}
  for (const s of r.data?.scores ?? []) out[s.id] = s
  return out
}
