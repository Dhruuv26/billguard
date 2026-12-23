import type { FindingType, Severity } from './types'

export const TYPE_LABEL: Record<FindingType, string> = {
  price_mismatch: 'Wrong unit price',
  discount_missed: 'Discount not applied',
  discount_wrong: 'Discount too small',
  unauthorized_fee: 'Fee not allowed',
  excess_fee: 'Fee over the cap',
  duplicate_line: 'Billed twice',
  arithmetic_error: 'Arithmetic error',
  tax_error: 'GST error',
  sla_credit_missing: 'SLA credit missing',
}

export const SEVERITY_LABEL: Record<Severity, string> = { high: 'High', medium: 'Medium', low: 'Low' }
