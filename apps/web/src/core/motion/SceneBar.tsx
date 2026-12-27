/* Е1ж — лента „Език на сцената“ над живите екрани: речникът на движението (живи знаци), колко движение,
 * колко обяснения, ⟲ „Какво стана току-що“. Същото значение на знаците навсякъде в продукта. */
import { useEffect, useState, useSyncExternalStore } from 'react'
import { audioWaiting, setSound, soundOn, subscribeSound, tick } from './sound'
import { setPref, usePrefs } from '../prefs'
import type { Motion } from '../prefs'
import { t, useLang } from '../../i18n'
import { motionBus } from './bus'
import { resetSeen } from './captions'
import './motion.css'

export const LEXICON = ['packet', 'blocked', 'heard', 'quiet', 'silent', 'new', 'noise', 'echo'] as const

export function LexSign({ k }: { k: (typeof LEXICON)[number] }) {
  return <span className={`mv-lex mv-lex--${k}`} aria-hidden="true"><i /><b /></span>
}

/** Звукът живее със сцената, не с менюто: свири и когато „Изглед“ е затворено. */
export function SceneSound() {
  const on = useSyncExternalStore(subscribeSound, soundOn, () => false)
  useEffect(() => (on ? motionBus.subscribe((e) => { if (e.k === 'block' && !e.replay) tick() }) : undefined), [on])
  useEffect(() => motionBus.subscribe(() => {}), [])      // държи потока жив, за „Какво стана току-що“
  return null
}

export default function SceneBar() {
  useLang()
  const { motion, explain } = usePrefs()
  const [open, setOpen] = useState(false)
  const [n, setN] = useState(0)
  const [rep, setRep] = useState(motionBus.replaying)
  const sst = useSyncExternalStore(subscribeSound, () => (soundOn() ? (audioWaiting() ? 'wait' : 'on') : 'off'), () => 'off')
  const snd = sst !== 'off'
  useEffect(() => {
    const off = motionBus.subscribe(() => {})                 // държи потока жив, докато лентата е на екрана
    const off2 = motionBus.onReplay(() => setRep(motionBus.replaying))
    const iv = setInterval(() => setN(motionBus.recentCount()), 1000)
    return () => { off(); off2(); clearInterval(iv) }
  }, [])
  return (
    <div className="mv-bar">
      <button type="button" className={`dash-btn${open ? ' dash-btn--go' : ''}`} aria-expanded={open} onClick={() => setOpen(!open)} title={t('mv.lex_h')}>◎ {t('mv.lex')}</button>
      <label className="mv-sel" title={t('mv.motion_h')}>{t('mv.motion')}:
        <select value={motion} onChange={(e) => setPref({ motion: e.target.value as Motion })}>
          <option value="auto">{t('mv.m.auto')}</option><option value="full">{t('mv.m.full')}</option><option value="calm">{t('mv.m.calm')}</option><option value="off">{t('mv.m.off')}</option>
        </select>
      </label>
      <button type="button" className="dash-btn" onClick={() => { if (explain === 'expert') resetSeen(); setPref({ explain: explain === 'expert' ? 'beginner' : 'expert' }) }} title={t('mv.explain_h')}>
        {t('mv.explain')}: <b>{t(explain === 'expert' ? 'mv.e.expert' : 'mv.e.beginner')}</b></button>
      <button type="button" className={`dash-btn${snd ? ' dash-btn--go' : ''}`} aria-pressed={snd} onClick={() => setSound(sst === 'wait' ? true : !snd)} title={t('mv.sound_h')}>{snd ? '🔊' : '🔈'} {t('mv.sound')}: <b>{t(snd ? 'mv.sound_on' : 'mv.sound_off')}</b>{sst === 'wait' && <small> {t('mv.sound_wait')}</small>}</button>
      <button type="button" className="dash-btn" disabled={!n && !rep} onClick={() => (rep ? motionBus.stopReplay() : motionBus.replay(0.5))} title={t('mv.replay_h')}>
        {rep ? `■ ${t('mv.replay_stop')}` : `⟲ ${t('mv.replay', { n })}`}</button>
      {open && (
        <div className="mv-lexpanel" role="region" aria-label={t('mv.lex')}>
          {LEXICON.map((k) => <div key={k} className="mv-lexitem"><LexSign k={k} /><span><b>{t(`mv.l.${k}`)}</b><em>{t(`mv.l.${k}_d`)}</em></span></div>)}
          <p className="mv-lexnote">{t('mv.lex_note')}</p>
        </div>
      )}
    </div>
  )
}
