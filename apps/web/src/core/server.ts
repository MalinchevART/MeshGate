/* Името на този сървър (напр. „DevOps“) — за да се знае в кой MeshGate си влязъл. Основният сървър няма име и не показва нищо. */
import { useEffect, useState } from 'react'
import { api } from '../api'

let name = ''
let asked: Promise<string> | null = null
export const serverTitle = () => (name ? `MeshGate ${name}` : 'MeshGate')
export function useServerName(): string {
  const [n, setN] = useState(name)
  useEffect(() => {
    let on = true
    asked ??= api<{ name: string }>('/v1/system/name').then((d) => (name = d.name)).catch(() => { asked = null; return '' })
    void asked.then((x) => { if (on) setN(x) })
    return () => { on = false }
  }, [])
  return n
}
