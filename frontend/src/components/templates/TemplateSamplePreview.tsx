import type { DocumentLayoutKey, DocumentPaperSize } from '@/types/quotationDocument'

export interface TemplatePreviewConfig {
  name: string
  layout_key: DocumentLayoutKey
  document_title: string
  paper_size: DocumentPaperSize
  primary_color: string
  accent_color: string
  margin_top_mm?: number | string
  margin_bottom_mm?: number | string
  margin_left_mm?: number | string
  margin_right_mm?: number | string
  use_company_logo?: boolean
  header_text?: string | null
  footer_text?: string | null
  signatory_label?: string
  signatory_name?: string | null
  show_customer_signature?: boolean
  customer_signatory_label?: string
  show_company_address?: boolean
  show_company_gstin?: boolean
  show_company_contact?: boolean
  show_hsn_sac?: boolean
  show_item_code?: boolean
  show_item_description?: boolean
  show_discount_column?: boolean
  show_gst_column?: boolean
  show_gst_breakup?: boolean
  show_advance_balance?: boolean
  show_amount_in_words?: boolean
  show_payment_terms?: boolean
  show_terms_and_conditions?: boolean
  show_customer_notes?: boolean
  show_signature_block?: boolean
  show_page_numbers?: boolean
  show_draft_watermark?: boolean
  default_payment_terms?: string | null
  default_terms_and_conditions?: string | null
  default_customer_notes?: string | null
}

const SAMPLE_ROWS = [
  { code: 'CW-25', hsn: '8544', name: 'Polycab copper wire · 2.5 sq mm', desc: 'FR-LSH insulated electrolytic copper', qty: '100', unit: 'Mtr', rate: '50.00', gst: '18%', amount: '5,000.00', section: 'A' },
  { code: 'SW-6A', hsn: '8536', name: 'Modular switch · 6A', desc: '1-way flame-retardant polycarbonate', qty: '15', unit: 'Nos', rate: '120.00', gst: '18%', amount: '1,800.00', section: 'A' },
  { code: 'LT-20W', hsn: '9405', name: 'LED light · 20W', desc: 'Cool white recessed panel light', qty: '10', unit: 'Nos', rate: '450.00', gst: '18%', amount: '4,500.00', section: 'A' },
  { code: 'CB-32SP', hsn: '8536', name: 'MCB · 32A SP', desc: 'C-Curve 10kA breaking capacity', qty: '5', unit: 'Nos', rate: '385.00', gst: '18%', amount: '1,925.00', section: 'A' },
  { code: 'LB-FAN', hsn: '9954', name: 'Fan point wiring labour', desc: 'Point wiring, box fixing & testing', qty: '8', unit: 'Point', rate: '450.00', gst: '18%', amount: '3,600.00', section: 'B' },
  { code: 'LB-LGT', hsn: '9954', name: 'Light point wiring labour', desc: 'Concealed conduit wiring & testing', qty: '12', unit: 'Point', rate: '350.00', gst: '18%', amount: '4,200.00', section: 'B' },
]

function clampFontSize(desired: number, text: string, maxWidth: number): number {
  const est = text.length * 0.58
  if (est <= 0) return desired
  return Math.max(8, Math.min(desired, maxWidth / est))
}

function hexOrFallback(val: string | undefined, fallback: string): string {
  if (!val) return fallback
  return /^#[0-9a-fA-F]{6}$/.test(val.trim()) ? val.trim() : fallback
}

export function TemplateSamplePreview({
  template,
  companyName = 'Shree Sai Electrical',
  page = 1,
  logoUrl = null,
  className = '',
}: {
  template: TemplatePreviewConfig
  companyName?: string
  page?: 1 | 2
  logoUrl?: string | null
  className?: string
}) {
  const primary = hexOrFallback(template.primary_color, '#192E46')
  const accent = hexOrFallback(template.accent_color, '#225BDC')
  const gray = '#52667B'
  const rule = '#D0DAE4'
  const boq = template.layout_key === 'detailed_boq'
  const modern = template.layout_key === 'modern_professional'
  const isLetter = template.paper_size === 'LETTER'
  const W = 700
  const H = isLetter ? 906 : 990
  const heading = (template.document_title || (boq ? 'BILL OF QUANTITIES' : 'QUOTATION')).toUpperCase()
  const signLabel = template.signatory_label || 'Authorized Signatory'
  const custSignLabel = template.customer_signatory_label || 'Customer Acceptance'

  // Reflect margin adjustments visibly (scaled cleanly)
  const ml = Math.max(24, Math.min(62, Number(template.margin_left_mm ?? 14) * 2.5))
  const mr = Math.max(24, Math.min(62, Number(template.margin_right_mm ?? 14) * 2.5))
  const mt = Math.max(16, Math.min(48, Number(template.margin_top_mm ?? 14) * 1.9))
  const contentW = W - ml - mr
  const rightX = W - mr

  if (page === 2) {
    return (
      <svg
        xmlns="http://www.w3.org/2000/svg"
        role="img"
        aria-label={`${template.name} sample quotation page 2`}
        viewBox={`0 0 ${W} ${H}`}
        fontFamily="Inter, system-ui, Arial, sans-serif"
        className={`block w-full h-auto bg-white ${className}`.trim()}
      >
        <rect x={0} y={0} width={W} height={H} fill="#FFFFFF" />
        <rect x={0} y={0} width={W} height={8} fill={accent} />
        <text x={ml} y={mt + 28} fontSize={14} fontWeight={700} fill={primary}>
          {companyName}
        </text>
        <text x={rightX} y={mt + 28} fontSize={12} fill={gray} textAnchor="end">
          {heading} · WQ-0001
        </text>
        <rect x={ml} y={mt + 40} width={contentW} height={1.5} fill={accent} />

        {template.show_terms_and_conditions !== false && (
          <g>
            <text x={ml} y={mt + 84} fontSize={15} fontWeight={700} fill={accent}>
              Terms &amp; Conditions
            </text>
            {[
              '1. Prices quoted are valid for 30 days from the quotation date.',
              '2. Material brands are indicative; equivalents require client approval.',
              '3. Any extra points or concealed conduit work will be billed as actuals.',
              '4. Standard 12-month workmanship warranty applies after commissioning.',
              '5. Sample preview only — actual exports use your saved company defaults.',
            ].map((line, i) => (
              <text key={line} x={ml} y={mt + 116 + i * 26} fontSize={13} fill={primary}>
                {line}
              </text>
            ))}
          </g>
        )}

        {template.show_customer_notes !== false && (
          <g>
            <text x={ml} y={mt + 282} fontSize={14} fontWeight={700} fill={accent}>
              Customer Notes
            </text>
            <text x={ml} y={mt + 308} fontSize={12.5} fill={gray}>
              {template.default_customer_notes?.trim() ||
                'Site power and safe material storage to be provided by the client during installation.'}
            </text>
          </g>
        )}

        {(template.show_signature_block !== false || template.show_customer_signature !== false) && (
          <g>
            <rect x={ml} y={H - 180} width={contentW} height={1} fill={rule} />
            {template.show_customer_signature !== false && (
              <g>
                <rect x={ml} y={H - 108} width={210} height={1} fill={rule} />
                <text x={ml + 105} y={H - 88} fontSize={12.5} fontWeight={700} fill={primary} textAnchor="middle">
                  {custSignLabel}
                </text>
              </g>
            )}
            {template.show_signature_block !== false && (
              <g>
                <rect x={rightX - 210} y={H - 108} width={210} height={1} fill={rule} />
                <text x={rightX - 105} y={H - 88} fontSize={12.5} fontWeight={700} fill={primary} textAnchor="middle">
                  {signLabel}
                </text>
                {template.signatory_name && (
                  <text x={rightX - 105} y={H - 70} fontSize={11.5} fill={gray} textAnchor="middle">
                    {template.signatory_name}
                  </text>
                )}
              </g>
            )}
          </g>
        )}

        <rect x={0} y={H - 43} width={W} height={43} fill={accent} opacity={modern ? 1 : 0.07} />
        <text x={ml} y={H - 16} fontSize={11.5} fontWeight={700} fill={modern ? '#FFFFFF' : gray}>
          {template.footer_text?.trim() || 'SAMPLE QUOTATION'}
        </text>
        {template.show_page_numbers !== false && (
          <text x={rightX} y={H - 16} fontSize={11.5} fill={modern ? '#FFFFFF' : gray} textAnchor="end">
            Page 2 of 2
          </text>
        )}
      </svg>
    )
  }

  const cy = modern ? mt + 150 : boq ? mt + 120 : mt + 178
  const rowH = boq ? 34 : template.show_item_description ? 48 : modern ? 42 : 38
  let curY = cy + 72
  const tableStartY = curY
  const showCode = Boolean(template.show_item_code)
  const showHsn = Boolean(template.show_hsn_sac)
  const showGst = Boolean(template.show_gst_column)

  const renderBrandMark = (cx: number, bcy: number) =>
    template.use_company_logo !== false ? (
      logoUrl ? (
        <image href={logoUrl} x={cx - 24} y={bcy - 24} width={48} height={48} preserveAspectRatio="xMidYMid meet" />
      ) : (
        <g transform={`translate(${cx} ${bcy})`}>
          <circle r={24} fill={accent} />
          <path fill="#FFFFFF" d="M3-17 -12 4h9l-1 13L12-4H3l4-13Z" />
        </g>
      )
    ) : null

  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      role="img"
      aria-label={`${template.name} sample quotation`}
      viewBox={`0 0 ${W} ${H}`}
      fontFamily="Inter, system-ui, Arial, sans-serif"
      className={`block w-full h-auto bg-white ${className}`.trim()}
    >
      <rect x={0} y={0} width={W} height={H} fill="#FFFFFF" />

      {/* Draft Watermark */}
      {template.show_draft_watermark !== false && (
        <text
          x={W / 2}
          y={H / 2}
          fontSize={88}
          fontWeight={700}
          fill={accent}
          opacity={0.045}
          textAnchor="middle"
          transform={`rotate(-28 ${W / 2} ${H / 2})`}
        >
          DRAFT
        </text>
      )}

      {/* Header layout variants */}
      {modern ? (
        <g>
          <rect x={0} y={0} width={W} height={mt + 122} fill={accent} opacity={0.08} />
          <rect x={0} y={0} width={W} height={7} fill={accent} />
          <path d={`M520 7h180v${mt + 115}H612Z`} fill={accent} opacity={0.08} />
          <path d={`M604 7h96v${mt + 115}Z`} fill={accent} opacity={0.14} />
          {renderBrandMark(ml + 26, mt + 44)}
          <text
            x={template.use_company_logo !== false ? ml + 64 : ml}
            y={mt + 40}
            fontSize={clampFontSize(24, companyName, 340)}
            fontWeight={700}
            fill={primary}
          >
            {companyName}
          </text>
          {(template.show_company_address !== false || template.show_company_contact !== false) && (
            <text
              x={template.use_company_logo !== false ? ml + 64 : ml}
              y={mt + 63}
              fontSize={11}
              fontWeight={700}
              fill={accent}
            >
              {template.header_text?.trim() || 'ELECTRICAL CONTRACTORS • PUNE'}
            </text>
          )}
          {template.show_company_gstin !== false && (
            <text
              x={template.use_company_logo !== false ? ml + 64 : ml}
              y={mt + 81}
              fontSize={11}
              fill={gray}
            >
              GSTIN: 27AABCS1429B1Z5
            </text>
          )}
          <text x={rightX} y={mt + 42} fontSize={clampFontSize(22, heading, 200)} fontWeight={700} fill={accent} textAnchor="end">
            {heading}
          </text>
          <text x={rightX} y={mt + 65} fontSize={13} fontWeight={700} fill={primary} textAnchor="end">
            WQ-0001
          </text>
        </g>
      ) : boq ? (
        <g>
          <rect x={0} y={0} width={W} height={10} fill={accent} />
          {renderBrandMark(ml + 26, mt + 40)}
          <text
            x={template.use_company_logo !== false ? ml + 64 : ml}
            y={mt + 36}
            fontSize={clampFontSize(23, companyName, 300)}
            fontWeight={700}
            fill={primary}
          >
            {companyName}
          </text>
          <text
            x={template.use_company_logo !== false ? ml + 64 : ml}
            y={mt + 58}
            fontSize={12.5}
            fill={gray}
          >
            {template.header_text?.trim() || 'Electrical contractors • Pune'}
            {template.show_company_gstin !== false ? ' · GSTIN: 27AABCS1429B1Z5' : ''}
          </text>
          <text x={rightX} y={mt + 34} fontSize={clampFontSize(19, heading, 230)} fontWeight={700} fill={accent} textAnchor="end">
            {heading}
          </text>
          <text x={rightX} y={mt + 58} fontSize={12} fill={gray} textAnchor="end">
            Ref. WQ-0001 / Revision 01
          </text>
          <rect x={ml} y={mt + 88} width={contentW} height={2} fill={accent} />
        </g>
      ) : (
        <g>
          <rect x={ml} y={mt} width={contentW} height={4} fill={accent} />
          <rect x={ml} y={mt + 8} width={contentW} height={1} fill={accent} />
          <text
            x={W / 2}
            y={mt + 54}
            fontSize={clampFontSize(28, companyName.toUpperCase(), contentW - 40)}
            fontWeight={700}
            fill={primary}
            textAnchor="middle"
          >
            {companyName.toUpperCase()}
          </text>
          {(template.show_company_address !== false || template.show_company_contact !== false) && (
            <text x={W / 2} y={mt + 78} fontSize={12.5} fill={gray} textAnchor="middle">
              {template.header_text?.trim() || 'Electrical contractors • Pune, Maharashtra'}
              {template.show_company_gstin !== false ? ' • GSTIN: 27AABCS1429B1Z5' : ''}
            </text>
          )}
          <rect x={ml} y={mt + 96} width={contentW} height={1} fill={accent} />
          <text x={W / 2} y={mt + 129} fontSize={clampFontSize(20, heading, 400)} fontWeight={700} fill={accent} textAnchor="middle">
            {heading}
          </text>
          <rect x={ml} y={mt + 144} width={contentW} height={1} fill={accent} />
        </g>
      )}

      {/* Customer & Meta Block */}
      <text x={ml} y={cy} fontSize={11} fontWeight={700} fill={gray}>
        QUOTED TO
      </text>
      <text x={ml} y={cy + 23} fontSize={17} fontWeight={700} fill={primary}>
        Patil Enterprises
      </text>
      <text x={ml} y={cy + 44} fontSize={13} fill={gray}>
        Residential wiring / Kothrud, Pune
      </text>
      {[
        ['Quote no.', 'WQ-0001'],
        ['Date', '27 Dec 2026'],
        ['Validity', '30 days'],
      ].map(([k, v], i) => (
        <g key={k}>
          <text x={rightX - 185} y={cy + i * 21} fontSize={12.5} fill={gray}>
            {k}
          </text>
          <text x={rightX} y={cy + i * 21} fontSize={12.5} fontWeight={700} fill={primary} textAnchor="end">
            {v}
          </text>
        </g>
      ))}

      {/* Table Header */}
      <rect x={ml} y={curY} width={contentW} height={36} fill={modern ? accent : boq ? '#13665D' : '#F7F1E9'} />
      <text x={ml + 10} y={curY + 23} fontSize={11.5} fontWeight={700} fill={modern || boq ? '#FFFFFF' : primary}>
        #
      </text>
      <text x={ml + 38} y={curY + 23} fontSize={11.5} fontWeight={700} fill={modern || boq ? '#FFFFFF' : primary}>
        Description{showCode ? ' (Code)' : ''}{showHsn ? ' · HSN' : ''}
      </text>
      <text x={rightX - 245} y={curY + 23} fontSize={11.5} fontWeight={700} fill={modern || boq ? '#FFFFFF' : primary} textAnchor="end">
        Qty
      </text>
      <text x={rightX - 195} y={curY + 23} fontSize={11.5} fontWeight={700} fill={modern || boq ? '#FFFFFF' : primary}>
        Unit
      </text>
      {showGst && (
        <text x={rightX - 140} y={curY + 23} fontSize={11} fontWeight={700} fill={modern || boq ? '#FFFFFF' : primary} textAnchor="end">
          GST
        </text>
      )}
      <text x={rightX - 96} y={curY + 23} fontSize={11.5} fontWeight={700} fill={modern || boq ? '#FFFFFF' : primary} textAnchor="end">
        Rate (₹)
      </text>
      <text x={rightX - 10} y={curY + 23} fontSize={11.5} fontWeight={700} fill={modern || boq ? '#FFFFFF' : primary} textAnchor="end">
        Amount (₹)
      </text>
      {(() => {
        curY += 36
        const elements: React.ReactNode[] = []
        SAMPLE_ROWS.forEach((row, i) => {
          if (boq && (i === 0 || i === 4)) {
            elements.push(
              <g key={`sec-${i}`}>
                <rect x={ml} y={curY} width={contentW} height={28} fill={accent} opacity={0.1} />
                <text x={ml + 10} y={curY + 19} fontSize={12.5} fontWeight={700} fill={accent}>
                  {i === 0 ? 'A   Electrical materials' : 'B   Installation & labour'}
                </text>
              </g>,
            )
            curY += 28
          }
          if (modern && i % 2 === 1) {
            elements.push(<rect key={`alt-${i}`} x={ml} y={curY} width={contentW} height={rowH} fill="#F3F7FA" />)
          }
          const textY = template.show_item_description ? curY + 20 : curY + rowH / 2 + 4
          const label = `${row.name}${showCode ? ` [${row.code}]` : ''}${showHsn ? ` (${row.hsn})` : ''}`
          elements.push(
            <g key={`row-${i}`}>
              <text x={ml + 10} y={textY} fontSize={12.5} fill={primary}>
                {i + 1}
              </text>
              <text x={ml + 38} y={textY} fontSize={clampFontSize(12.5, label, contentW - 305)} fontWeight={template.show_item_description ? 700 : 400} fill={primary}>
                {label}
              </text>
              {template.show_item_description && (
                <text x={ml + 38} y={textY + 16} fontSize={10.5} fill={gray}>
                  {row.desc}
                </text>
              )}
              <text x={rightX - 245} y={textY} fontSize={12.5} fill={primary} textAnchor="end">
                {row.qty}
              </text>
              <text x={rightX - 195} y={textY} fontSize={12.5} fill={primary}>
                {row.unit}
              </text>
              {showGst && (
                <text x={rightX - 140} y={textY} fontSize={11.5} fill={gray} textAnchor="end">
                  {row.gst}
                </text>
              )}
              <text x={rightX - 96} y={textY} fontSize={12.5} fill={primary} textAnchor="end">
                {row.rate}
              </text>
              <text x={rightX - 10} y={textY} fontSize={12.5} fontWeight={700} fill={primary} textAnchor="end">
                {row.amount}
              </text>
              <rect x={ml} y={curY + rowH - 1} width={contentW} height={1} fill={rule} />
            </g>,
          )
          curY += rowH
          if (boq && (i === 3 || i === 5)) {
            elements.push(
              <g key={`sub-${i}`}>
                <text x={rightX - 110} y={curY + 19} fontSize={12} fontWeight={700} fill={gray} textAnchor="end">
                  Section subtotal
                </text>
                <text x={rightX - 10} y={curY + 19} fontSize={12.5} fontWeight={700} fill={accent} textAnchor="end">
                  {i === 3 ? '13,225.00' : '7,800.00'}
                </text>
                <rect x={ml} y={curY + 26} width={contentW} height={1} fill={rule} />
              </g>,
            )
            curY += 27
          }
        })
        if (!modern) {
          elements.push(
            <rect key="border-l" x={ml} y={tableStartY} width={1} height={curY - tableStartY} fill={rule} />,
            <rect key="border-r" x={rightX - 1} y={tableStartY} width={1} height={curY - tableStartY} fill={rule} />,
          )
        }
        return elements
      })()}

      {/* Totals & Terms block */}
      {(() => {
        const sy = Math.min(curY + 24, H - 270)
        return (
          <g>
            {template.show_payment_terms !== false && (
              <g>
                <text x={ml} y={sy} fontSize={14} fontWeight={700} fill={accent}>
                  Payment terms
                </text>
                <text x={ml} y={sy + 23} fontSize={12.5} fill={primary}>
                  {template.default_payment_terms?.trim().slice(0, 44) || '30% advance on confirmation.'}
                </text>
                <text x={ml} y={sy + 42} fontSize={12.5} fill={gray}>
                  Balance due on completion.
                </text>
              </g>
            )}
            {template.show_advance_balance !== false && (
              <g>
                <text x={ml} y={sy + 82} fontSize={11.5} fontWeight={700} fill={gray}>
                  Requested advance
                </text>
                <text x={ml} y={sy + 108} fontSize={20} fontWeight={700} fill={primary}>
                  ₹7,070.71
                </text>
              </g>
            )}
            {[
              ['Subtotal', '21,025.00'],
              ['Discount (5%)', '−1,051.25'],
              ['Taxable amount', '19,973.75'],
              ...(template.show_gst_breakup !== false
                ? [
                    ['CGST (9%)', '1,797.64'],
                    ['SGST (9%)', '1,797.64'],
                  ]
                : [['GST (18%)', '3,595.28']]),
            ].map(([k, v], i) => (
              <g key={k}>
                <text x={rightX - 275} y={sy + i * 21} fontSize={12.5} fill={gray}>
                  {k}
                </text>
                <text x={rightX - 10} y={sy + i * 21} fontSize={12.5} fontWeight={700} fill={primary} textAnchor="end">
                  {v}
                </text>
              </g>
            ))}
            <rect
              x={rightX - 290}
              y={sy + (template.show_gst_breakup !== false ? 104 : 84)}
              width={290}
              height={44}
              fill={accent}
              opacity={modern ? 1 : 0.1}
            />
            <text
              x={rightX - 276}
              y={sy + (template.show_gst_breakup !== false ? 131 : 111)}
              fontSize={14}
              fontWeight={700}
              fill={modern ? '#FFFFFF' : primary}
            >
              Grand total
            </text>
            <text
              x={rightX - 12}
              y={sy + (template.show_gst_breakup !== false ? 132 : 112)}
              fontSize={19}
              fontWeight={700}
              fill={modern ? '#FFFFFF' : accent}
              textAnchor="end"
            >
              ₹23,569.03
            </text>
            {template.show_amount_in_words !== false && (
              <text x={ml} y={H - 96} fontSize={11} fill={gray}>
                Amount in words: Rupees Twenty-Three Thousand Five Hundred Sixty-Nine and Three Paise Only
              </text>
            )}
          </g>
        )
      })()}

      {/* Signature Strip */}
      <rect x={ml} y={H - 84} width={contentW} height={1} fill={rule} />
      {template.show_signature_block !== false && (
        <g>
          <rect x={rightX - 190} y={H - 58} width={190} height={1} fill={rule} />
          <text x={rightX - 95} y={H - 42} fontSize={11} fontWeight={700} fill={primary} textAnchor="middle">
            {signLabel}
          </text>
        </g>
      )}
      <rect x={0} y={H - 36} width={W} height={36} fill={accent} opacity={modern ? 1 : 0.07} />
      <text x={ml} y={H - 13} fontSize={11} fontWeight={700} fill={modern ? '#FFFFFF' : gray}>
        {template.footer_text?.trim() || 'SAMPLE QUOTATION'}
      </text>
      {template.show_page_numbers !== false && (
        <text x={rightX} y={H - 13} fontSize={11} fill={modern ? '#FFFFFF' : gray} textAnchor="end">
          Page 1 of 2
        </text>
      )}
    </svg>
  )
}
