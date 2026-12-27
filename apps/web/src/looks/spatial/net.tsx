/* Един модел на мрежата за страниците на облика (контекст) — зарежда се само на екраните, които го ползват. */
import { createContext, useContext } from 'react'
import type { ReactNode } from 'react'
import { useLang } from '../../i18n'
import { useNet } from './data'
import type { NetModel } from './data'

const NetCtx = createContext<NetModel | null>(null)
export function NetProvider({ children }: { children: ReactNode }) {
  const lang = useLang()
  const net = useNet(lang)
  return <NetCtx.Provider value={net}>{children}</NetCtx.Provider>
}
export function useNetCtx(): NetModel {
  const v = useContext(NetCtx)
  if (!v) throw new Error('useNetCtx() outside NetProvider')
  return v
}
