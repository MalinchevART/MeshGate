/* Профил → „Известия“: четирите отметки. Критично и аномалии изскачат на екрана в момента, в който се появят;
 * дневната справка — веднъж на ден при първото отваряне; звукът — двоен тон при ново критично събитие. */
import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { digestDue, freshAlerts } from '../core/alerts'
import type { AlertItem } from '../core/alerts'
import { liveStore, useLive } from '../core/live'
import { alarmTone, armAlarm } from '../core/motion/sound'
import { can } from '../core/perms'
import { usePrefs } from '../core/prefs'
import { navigate } from '../core/router'
import type { Me } from '../core/types'
import { t } from '../i18n'
import { peekTitle } from '../names'
import { Modal, useToast } from './ui'

type Crit = { event_key: string; kind: string; first_seen_at: string; status: string; payload: Record<string, any> }
type An = { id: number; kind: string; explain: string; first_ts: string; status: string }
const CRIT = '/v1/critical-events?status=open&hours=168&limit=500'
const tr = (k: string, fb: string) => { const v = t(k); return v === k ? fb : v }

export function critText(e: Pick<Crit, 'event_key' | 'kind' | 'payload'>, nameOf: (id: string) => string = peekTitle): string {
  const p = e.payload ?? {}
  const who = p.node ? nameOf(String(p.node)) : p.rule ?? (p.check ? tr(`hlt.c.${p.check}`, p.detail ?? p.check) : e.event_key)
  return `${tr(`alr.kind.${e.kind}`, e.kind)}: ${who}`
}

/** Новото спрямо предишното четене; при спряна отметка паметта се чисти, за да не изскочи старото при включване. */
function useFresh<T extends AlertItem>(items: T[] | undefined, on: boolean, show: (fresh: T[]) => void) {
  const seen = useRef<Set<string> | null>(null)
  const cb = useRef(show); cb.current = show
  useEffect(() => {
    if (!on) { seen.current = null; return }
    if (!items) return
    const r = freshAlerts(seen.current, items)
    seen.current = r.seen
    if (r.fresh.length) cb.current(r.fresh)
  }, [items, on])
}

export default function ProfileAlerts({ me }: { me: Me }) {
  const n = usePrefs().notifications
  const toast = useToast()
  const [digest, setDigest] = useState<string | null>(null)
  const seesNet = can(me.perms, 'dashboard')
  // звукът е „при аларма“: следи критичните и когато изскачащото съобщение е спряно
  const watchCrit = seesNet && (n.critical || n.sound)
  const crit = useLive<{ events: Crit[] }>(CRIT, { interval: 10_000, enabled: watchCrit })
  const an = useLive<{ anomalies: An[] }>('/v1/analytics/anomalies?status=open&limit=500', { interval: 15_000, enabled: seesNet && n.anomalies })

  useEffect(() => { if (n.sound) return armAlarm() }, [n.sound])
  // useLive спира при скрит раздел, а точно тогава звукът е нужен: само критичните се четат и отзад
  useEffect(() => {
    if (!watchCrit || !n.sound) return
    const iv = setInterval(() => { if (document.hidden) void liveStore.refresh(CRIT) }, 20_000)
    return () => clearInterval(iv)
  }, [watchCrit, n.sound])

  useFresh(crit.data?.events?.map((e) => ({ ...e, id: e.event_key, since: e.first_seen_at })), watchCrit, (f) => {
    if (n.sound) alarmTone()
    if (!n.critical) return
    toast.push('danger', f.length === 1 ? critText(f[0]) : t('alr.more', { n: f.length, first: critText(f[0]) }),
      { title: t('alr.critical'), ...(document.hidden ? { duration: 0 } : {}) /* дошло отзад: стои, докато се върнеш и го затвориш */, action: { label: t('alr.see'), onClick: () => navigate('/monitor#events') } })
  })
  useFresh(an.data?.anomalies?.map((a) => ({ ...a, id: String(a.id), since: a.first_ts })), seesNet && n.anomalies, (f) => {
    toast.push('warning', f.length === 1 ? f[0].explain : t('alr.more', { n: f.length, first: f[0].explain }),
      { title: t('alr.anomaly'), action: { label: t('alr.see'), onClick: () => navigate(f.length === 1 ? `/anomalies/${f[0].id}` : '/dashboard') } })
  })

  useEffect(() => {
    if (!n.digest) return
    const key = `mg.digest.${me.id}`
    const read = () => { try { return localStorage.getItem(key) } catch { return null } }
    let off = false, busy = false
    const run = async () => {
      const day = digestDue(read(), new Date())
      if (!day || document.hidden || busy) return
      busy = true
      try {
        const r = await api<{ text: string }>('/v1/notifications/digest')
        if (off) return
        try { localStorage.setItem(key, day) } catch { /* private mode */ }
        toast.push('info', t('alr.digest_ready'), { title: t('me.notify.digest'), duration: 0, action: { label: t('alr.open'), onClick: () => setDigest(r.text) } })
      } catch { /* следващият опит е след минута */ } finally { busy = false }
    }
    void run()
    const iv = setInterval(() => void run(), 60_000)
    return () => { off = true; clearInterval(iv) }
  }, [n.digest, me.id, toast])

  return <Modal open={digest != null} onClose={() => setDigest(null)} title={t('me.notify.digest')}><pre className="alr-digest">{digest}</pre></Modal>
}
