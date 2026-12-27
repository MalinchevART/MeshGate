/* Връзката с n8n (общо за NOC и Метро): четирите проверки на живо, двата ключа, които n8n иска, и как се започва.
 * Тайните излизат тук, до бутона, а не в края на страницата. */
import { useState } from 'react'
import WizardPanel from '../../../components/WizardPanel'
import { t, useLang } from '../../../i18n'
import { makeN8nMqtt, makeN8nToken } from './incident'
import type { Secret } from './incident'

export default function N8nConnect({ acc }: { acc: boolean }) {
  useLang()
  const [s, setS] = useState<Secret | null>(null), [err, setErr] = useState<string | null>(null)
  const get = (f: () => Promise<Secret>) => () => { setErr(null); f().then(setS).catch((e) => setErr(e.message)) }
  return (
    <div className="n8c">
      <WizardPanel kind="n8n" title={false} />
      {acc ? <div className="n8c-b"><button type="button" className="ui-btn ui-btn--go" onClick={get(makeN8nMqtt)}>{t('ops.n8n.mk_mqtt')}</button><button type="button" className="ui-btn ui-btn--go" onClick={get(makeN8nToken)}>{t('ops.n8n.mk_token')}</button></div>
        : <p>{t('adx.r_acc_only')}</p>}
      {err && <p role="alert" className="n8c-err">{err}</p>}
      {s && <div className="ihx-cred" role="status"><p><b>{s.title}</b></p>{s.lines.map((l) => <p key={l} className="mono">{l}</p>)}<button type="button" className="ui-btn" onClick={() => setS(null)}>{t('ops.n8n.hide')}</button></div>}
      <details className="mo"><summary>{t('ops.n8n.steps')}</summary><ol><li>{t('ops.n8n.s1')}</li><li>{t('ops.n8n.s2')}</li><li>{t('ops.n8n.s5')}</li></ol></details>
    </div>)
}
