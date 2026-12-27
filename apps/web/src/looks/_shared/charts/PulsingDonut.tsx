/* Е1ж — пръстен на защитите, чийто сектор пулсира, когато защитата хване пакет (куката е само тук, не в цялата карта). */
import type { ComponentProps } from 'react'
import { useGuardPulse } from '../../../core/motion/hooks'
import Donut from './Donut'

export default function PulsingDonut(props: Omit<ComponentProps<typeof Donut>, 'pulse'>) {
  const pulse = useGuardPulse()
  return <Donut {...props} pulse={pulse} />
}
