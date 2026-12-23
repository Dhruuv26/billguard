import { SEVERITY_LABEL } from '../lib/labels'
import type { Severity } from '../lib/types'

const COLOR: Record<Severity, string> = { high: 'text-high bg-highsoft', medium: 'text-med bg-medsoft', low: 'text-low bg-lowsoft' }

export function SeverityTag({ severity }: { severity: Severity }) {
  return <span className={`tag w-[76px] text-center ${COLOR[severity]}`}>{SEVERITY_LABEL[severity]}</span>
}
