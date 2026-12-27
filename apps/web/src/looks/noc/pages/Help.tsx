/* Помощ (NOC): темите са общи с Метро (looks/_shared/HelpTopics); клавишни комбинации (вкл. на NOC: W/F, J/K, Esc), знаци и цветове — в 3 изгледа. */
import { Glyph, MG_BUILD, MG_COMMIT } from '../../../components/kit'
import { GLYPHS, GROUP_TITLES } from '../../../core/glyphs'
import type { GlyphGroup } from '../../../core/glyphs'
import { RELEASES } from '../../../core/releases'
import { t, useLang } from '../../../i18n'
import type { PageProps } from '../../types'
import { Card, PageTitle } from '../kit'
import HelpTopics from '../../_shared/HelpTopics'

const KEYS: [string[], string][] = [[['Ctrl', 'K'], 'help.key_search'], [['Esc'], 'noc.help.k_esc'], [['↑', '↓', 'Enter'], 'help.key_nav'], [['W'], 'noc.help.k_wall'], [['F'], 'noc.help.k_focus'], [['J', 'K'], 'noc.help.k_queue']]

export default function NocHelp({ me }: PageProps) {
  const lang = useLang()
  return (
    <>
      <PageTitle title={t('help.title')} sub={t('g.help.what')} />
      <HelpTopics perms={me.perms} Panel={Card}>
          <Card title={t('rel.title')} sub={t('rel.sub', { b: MG_BUILD, c: MG_COMMIT })}>
            {RELEASES.map((r, i) => (
              <details key={r.v} id={`release-${r.v}`} open={i === 0}><summary><b>{r.v}</b> · {r.name[lang]} · {r.date}</summary>
                <ul>{r.items.map((x) => <li key={x.en}>{x[lang]}</li>)}</ul></details>))}
          </Card>
          <Card title={t('help.shortcuts')}>
            <dl className="noc-keys">{KEYS.map(([k, d]) => <div key={d}><dt>{k.map((x, i) => <span key={x}>{i > 0 && ' + '}<kbd>{x}</kbd></span>)}</dt><dd>{t(d)}</dd></div>)}</dl>
          </Card>
          <Card title={t('kit.legend_title')} sub={t('noc.help.legend_sub')}>
            {(Object.keys(GROUP_TITLES) as GlyphGroup[]).map((g) => (
              <div key={g}><h4 className="noc-h3">{GROUP_TITLES[g][lang]}</h4>
                <dl className="noc-legend-dl">{Object.entries(GLYPHS).filter(([, d]) => d.group === g).map(([id, d]) => <div key={id}><dt><Glyph id={id} /></dt><dd>{d[lang]}</dd></div>)}</dl></div>))}
          </Card>
      </HelpTopics>
    </>
  )
}
