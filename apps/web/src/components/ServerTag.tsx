import { useServerName } from '../core/server'

/** „MeshGate DevOps“: името на сървъра до логото, в лентата и на входа. */
export function ServerTag() {
  const n = useServerName()
  return n ? <strong className="server-tag">{n}</strong> : null
}
