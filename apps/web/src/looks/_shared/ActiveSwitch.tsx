/* Превключвател „Активни“ за дървото и панорамата; видът на бутоните е на екрана, в който стои. */
import { WINS, setWin, useWin } from '../../core/active'
import { t } from '../../i18n'

export default function ActiveSwitch({ cls = '', on = 'on' }: { cls?: string; on?: string }) {
  const w = useWin()
  return <>{WINS.map((k) => <button key={k} type="button" className={`${cls}${w === k ? ` ${on}` : ''}`.trim() || 'z'} aria-pressed={w === k} title={t(`act.${k}_h`)} onClick={() => setWin(k)}>{t(`act.${k}`)}</button>)}</>
}
