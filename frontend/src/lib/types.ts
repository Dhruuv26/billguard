// Mirrors backend/app/schemas.py. Money and percentages travel as strings (exact decimals).
export interface SourceRef { text: string; start: number | null; end: number | null }
export interface PriceTerm { item: string; unit_price: string; source?: SourceRef | null }
export interface VolumeDiscount { item: string | null; min_qty: number; inclusive: boolean; percent: string; source?: SourceRef | null }
export interface Tier { from_qty: number; to_qty: number | null; unit_price: string }
export interface TieredPricing { item: string; tiers: Tier[]; source?: SourceRef | null }
export interface FeeRule { name: string; allowed: boolean; max_amount: string | null; source?: SourceRef | null }
export interface SlaTerm { min_uptime_percent: string; credit_percent: string; applies_to?: string | null; source?: SourceRef | null }
export interface ContractTerms {
  vendor: string | null; contract_date: string | null
  prices: PriceTerm[]; volume_discounts: VolumeDiscount[]; tiered: TieredPricing[]; fee_rules: FeeRule[]
  gst_percent: string | null; sla: SlaTerm | null; unparsed: string[]
}
export interface InvoiceLine {
  id: number; description: string; qty: string; unit_price: string; line_total: string; is_fee: boolean; source?: SourceRef | null
}
export interface Invoice {
  vendor: string | null; invoice_no: string | null; invoice_date: string | null; lines: InvoiceLine[]
  subtotal: string | null; tax_amount: string | null; tax_percent: string | null; grand_total: string | null
  reported_uptime_percent: string | null
}
export type FindingType =
  | 'price_mismatch' | 'discount_missed' | 'discount_wrong' | 'unauthorized_fee' | 'excess_fee'
  | 'duplicate_line' | 'arithmetic_error' | 'tax_error' | 'sla_credit_missing'
export type Severity = 'high' | 'medium' | 'low'
export interface Finding {
  type: FindingType; severity: Severity; line_id: number | null
  expected: string; billed: string; overcharge: string; explanation: string
  contract_source?: SourceRef | null; invoice_source?: SourceRef | null
}
export interface AuditRequest { contract: ContractTerms; invoice: Invoice }
export interface AuditResult {
  findings: Finding[]; findings_total: string; gst_on_overcharges: string; total_overcharge: string
  notes: string[]; extraction_backend: string; fell_back: boolean
}
export interface ExtractResponse {
  contract: ContractTerms; invoice: Invoice; contract_text: string; invoice_text: string
  extraction_backend: string; extraction_label: string; fell_back: boolean; warnings: string[]; parse: Record<string, string>
}
export interface SampleInfo { id: string; title: string; blurb: string }
export interface DisputeResponse { subject: string; body: string; total_overcharge: string; polished: boolean; warnings: string[] }
export interface AiBackend { name: string; label: string; external: boolean; strategy?: 'hybrid' | 'llm' }  // external: the text is sent to a third party
export interface Health { status: string; ocr: boolean; backends: { rules: boolean; ai: boolean }; ai_backends: AiBackend[] }
