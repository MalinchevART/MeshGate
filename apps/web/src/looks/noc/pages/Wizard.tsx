/* Първи старт (NOC): истинска контролна листа — всяка стъпка се проверява по живите данни и сочи към мястото, където се прави.
 * 3 изгледа: стъпки (карти) · път (линия) · таблица. */
import { SetupPanel } from '../../_shared/SetupJournal'
import { can } from '../../../core/perms'
import { VizSwitch } from '../../../components/kit'
import { useLive } from '../../../core/live'
import { navigate } from '../../../core/router'
import { t, useLang } from '../../../i18n'
import { useShell } from '../../shellContext'
import type { PageProps } from '../../types'
import type { Bridge, Matrix } from '../data'
import { Card, PageTitle } from '../kit'

interface Step { id: string; done: boolean; to: string; act?: () => void }

export default function NocWizard(_p: PageProps) {
  useLang()
  const { me, defaultPassword, openPassword } = useShell()
  const br = useLive<Bridge[]>('/v1/bridges', { interval: 10_000 })
  const mx = useLive<Matrix>('/v1/gateways/matrix?hours=168', { interval: 20_000 })
  const brk = useLive<{ node_up?: boolean }>('/v1/broker/status', { interval: 10_000 })
  const ch = useLive<unknown[]>(can(me.perms, 'automation') ? '/v1/notifications' : null, { interval: 20_000 })
  const us = useLive<unknown[]>(can(me.perms, 'accounts') ? '/v1/admin/users' : null, { interval: 30_000 })
  const own = (mx.data?.gateways ?? []).some((g) => g.trust === 'trusted')
  const upBridge = (br.data ?? []).some((b) => b.enabled && b.health === 'up')
  const steps: Step[] = [
    { id: 'pw', done: !defaultPassword, to: '/me', act: openPassword },
    { id: 'broker', done: brk.data?.node_up !== false && brk.data != null, to: '/broker' },
    { id: 'gw', done: own, to: '/gateways' },
    { id: 'bridge', done: upBridge, to: '/bridges' },
    { id: 'guards', done: (br.data ?? []).length > 0, to: '/bridges' },
    { id: 'notify', done: !can(me.perms, 'automation') || (ch.data ?? []).length > 0, to: '/automation' },
    { id: 'user', done: !can(me.perms, 'accounts') || (us.data ?? []).length > 1, to: '/admin/users' },
  ]
  const done = steps.filter((s) => s.done).length
  const next = steps.find((s) => !s.done)
  const pct = Math.round((done / steps.length) * 100)
  const Go = ({ s }: { s: Step }) => <button type="button" className={`noc-act${s === next ? ' noc-act--primary' : ''}`} onClick={() => (s.act ? s.act() : navigate(s.to))}>{s.done ? t('noc.wiz.review') : t('noc.wiz.do')} →</button>
  // администраторът има подробния списък с журнал; останалите виждат кратката проверка
  if (can(me.perms, 'admin', 'configure')) return <><PageTitle title={t('nav.wizard')} sub={t('su.foot')} /><Card title={t('su.title')}><SetupPanel me={me} /></Card></>
  return (
    <>
      <PageTitle title={t('nav.wizard')} sub={t('noc.wiz.sub')} />
      <div className="noc-wiz__hero">
        <div className="noc-wiz__ring" title={t('noc.wiz.ring_h')} style={{ ['--p' as any]: `${pct * 3.6}deg` }}><b>{pct}%</b><span>{done}/{steps.length}</span></div>
        <div><h2>{next ? t(`noc.wiz.s.${next.id}`) : t('noc.wiz.all_done')}</h2><p>{next ? t(`noc.wiz.s.${next.id}.d`) : t('noc.wiz.all_done_d')}</p>{next && <Go s={next} />}</div>
      </div>
      <Card title={t('noc.wiz.steps')} sub={t('noc.wiz.steps_sub')} hint={t('h.wizard.check')}>
        <VizSwitch id="noc-wizard" views={[
          { id: 'cards', label: t('noc.wiz.v_cards'), render: () => (
            <div className="noc-wiz__cards">{steps.map((s, i) => <article key={s.id} className={`noc-wiz__card${s.done ? ' done' : ''}${s === next ? ' next' : ''}`}><span className="noc-wiz__n">{s.done ? '✓' : i + 1}</span><h3>{t(`noc.wiz.s.${s.id}`)}</h3><p>{t(`noc.wiz.s.${s.id}.d`)}</p><Go s={s} /></article>)}</div>) },
          { id: 'path', label: t('noc.wiz.v_path'), render: () => (
            <ol className="noc-wiz__path">{steps.map((s, i) => <li key={s.id} className={`${s.done ? 'done' : ''}${s === next ? ' next' : ''}`}><button type="button" onClick={() => (s.act ? s.act() : navigate(s.to))}><span>{s.done ? '✓' : i + 1}</span></button><strong>{t(`noc.wiz.s.${s.id}`)}</strong></li>)}</ol>) },
          { id: 'table', label: t('noc.viz.table'), render: () => (
            <table className="noc-table"><thead><tr><th>#</th><th>{t('noc.wiz.step')}</th><th>{t('noc.state')}</th><th /></tr></thead><tbody>{steps.map((s, i) => <tr key={s.id}><td>{i + 1}</td><td><b>{t(`noc.wiz.s.${s.id}`)}</b><div className="noc-dim">{t(`noc.wiz.s.${s.id}.d`)}</div></td><td>{s.done ? <span className="ok">✓ {t('noc.wiz.done')}</span> : <span className="warn">○ {t('noc.wiz.todo')}</span>}</td><td className="r"><Go s={s} /></td></tr>)}</tbody></table>) },
        ]} />
      </Card>
    </>
  )
}
