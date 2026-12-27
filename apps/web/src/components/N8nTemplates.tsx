import { useEffect, useState } from 'react'
import { api } from '../api'
import { useRoute } from '../core/router'
import './notify.css'
import { t, useLang } from '../i18n'

type Tpl = { id: string; title: string; desc: string; kinds: string[]; default_kind: string; action: string }
type Sample = { topic: string; payload: any; from_own_data: boolean }
type List = { templates: Tpl[]; setup: { broker_host: string; broker_port: number; mqtt_user: string } }
const big: React.CSSProperties = { fontSize: 'var(--fs-16)' }

/** №22: галерия шаблони — избор на шаблон и вид, примерно събитие от собствените данни, изтегляне на n8n JSON. */
export default function N8nTemplates() {
  useLang()
  const { query } = useRoute()
  const [list, setList] = useState<List | null>(null)
  const [sel, setSel] = useState<string>('')
  const [kind, setKind] = useState<string>('')
  const [sample, setSample] = useState<Sample | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const anomaly = query.get('anomaly')
  const wantKind = query.get('kind')

  useEffect(() => {
    api<List>('/v1/integrations/n8n/templates').then((l) => {
      setList(l)
      const pre = wantKind ? l.templates.find((x) => x.kinds.includes(wantKind)) : null
      const first = pre ?? l.templates[0]
      if (first) { setSel(first.id); setKind(pre && wantKind ? wantKind : first.default_kind) }
    }).catch((e) => setErr(e.message))
  }, [wantKind])

  const tpl = list?.templates.find((x) => x.id === sel)
  useEffect(() => {
    if (!tpl || !kind) return
    const q = `kind=${encodeURIComponent(kind)}${anomaly && kind === wantKind ? `&anomaly_id=${encodeURIComponent(anomaly)}` : ''}`
    api<Sample>(`/v1/integrations/n8n/templates/${tpl.id}/sample?${q}`).then(setSample).catch((e) => setErr(e.message))
  }, [tpl?.id, kind, anomaly, wantKind])  // eslint-disable-line react-hooks/exhaustive-deps

  const download = async () => {
    if (!tpl) return
    try {
      const wf = await api<any>(`/v1/integrations/n8n/templates/${tpl.id}/workflow?kind=${encodeURIComponent(kind)}`)
      const a = document.createElement('a')
      a.href = URL.createObjectURL(new Blob([JSON.stringify(wf, null, 2)], { type: 'application/json' }))
      a.download = `meshgate-${tpl.id}-${kind}.json`
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 2000)
    } catch (e: any) { setErr(e.message) }
  }
  if (!list) return err ? <div className="error">{err}</div> : <div className="empty">{t('ui.loading')}</div>
  return (
    <div id="n8n-templates" style={{ ...big, display: 'grid', gap: 12 }}>
      {err && <div className="error">{err}</div>}
      <div className="muted">{t('n8t.intro', { u: list.setup.mqtt_user })}</div>
      <div style={{ display: 'grid', gap: 8, gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))' }}>
        {list.templates.map((x) => (
          <button key={x.id} type="button" className={`chn-k chn-k--l${x.id === sel ? ' on' : ''}`}
                  onClick={() => { setSel(x.id); setKind(x.kinds.includes(kind) ? kind : x.default_kind) }}>
            <b>{x.title}</b><br /><span className="muted small">{x.desc}</span>
          </button>))}
      </div>
      {tpl && (
        <div style={{ display: 'grid', gap: 10 }}>
          <label>{t('n8t.kind')}: <select style={big} value={kind} onChange={(e) => setKind(e.target.value)}>{tpl.kinds.map((k) => <option key={k} value={k}>{k}</option>)}</select></label>
          <div className="mono">{t('n8t.topic')}: mg/events/{kind}</div>
          <div>
            <div className="muted small">{sample?.from_own_data ? t('n8t.sample_real') : t('n8t.sample_synth')}</div>
            <pre className="mono small" style={{ whiteSpace: 'pre-wrap', margin: '4px 0 0' }}>{sample ? JSON.stringify(sample.payload, null, 2) : '…'}</pre>
          </div>
          <div><button type="button" className="nav-btn" style={big} onClick={download}>⬇ {t('n8t.download')}</button></div>
          <div className="muted small">{t('n8t.after')}</div>
        </div>)}
    </div>
  )
}
