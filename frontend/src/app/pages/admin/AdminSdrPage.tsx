import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { Button } from '@/app/components/common/Button'
import { ApiError } from '@/app/services/api'
import {
  addSdrSuppression,
  deleteSdrSuppression,
  generateSdrDrafts,
  getSdrCompanyDetail,
  getSdrOverview,
  importSdrAgencies,
  listSdrCompanies,
  listSdrQueue,
  listSdrSuppressions,
  runSdrResearch,
  seedSdrCatalog,
  sendApprovedSdrBatch,
  updateSdrQueueItem,
  type SdrCompany,
  type SdrCountry,
  type SdrIcpTier,
  type SdrNiche,
  type SdrQueueApprovalStatus,
  type SdrQueueItem,
  type SdrSuppressionReason,
} from '@/app/services/adminSdr'
import { useAuthStore } from '@/app/store/useAuthStore'

type SdrTab = 'prospects' | 'queue' | 'suppressions'
type ImportMode = 'single' | 'csv'

const inputClass =
  'h-9 w-full rounded-md border border-mist bg-paper px-3 text-sm text-ink outline-none focus:border-forest'
const labelClass = 'mb-1 block text-xs font-medium uppercase tracking-wide text-ink-secondary'

const NICHE_LABELS: Record<SdrNiche, string> = {
  it_tech: 'IT & Tech',
  healthcare: 'Healthcare',
  finance: 'Finance',
  engineering: 'Engineering',
  federal: 'Federal',
  general: 'General',
}

const TIER_LABELS: Record<SdrIcpTier, string> = {
  tier_1: 'Tier 1',
  tier_2: 'Tier 2',
  skip: 'Skip',
}

function tierBadgeClass(tier: SdrIcpTier): string {
  if (tier === 'tier_1') return 'border-forest/30 bg-forest/10 text-forest'
  if (tier === 'tier_2') return 'border-amber-600/30 bg-amber-50 text-amber-800'
  return 'border-mist bg-paper text-graphite'
}

function statusBadgeClass(status: string): string {
  switch (status) {
    case 'approved':
    case 'sent':
    case 'researched':
    case 'converted':
      return 'border-forest/30 bg-forest/10 text-forest'
    case 'pending_review':
    case 'queued':
      return 'border-amber-600/30 bg-amber-50 text-amber-800'
    case 'rejected':
    case 'failed':
    case 'suppressed':
      return 'border-danger/30 bg-danger/10 text-danger'
    default:
      return 'border-mist bg-paper text-graphite'
  }
}

function errorMessage(err: unknown, fallback: string): string {
  if (err instanceof ApiError) return err.message
  if (err instanceof Error && err.message) return err.message
  return fallback
}

function QueueReviewCard({
  item,
  busy,
  onSave,
}: {
  item: SdrQueueItem
  busy: boolean
  onSave: (
    itemId: number,
    payload: {
      subject?: string
      body?: string
      approval_status: 'pending_review' | 'approved' | 'rejected'
    },
  ) => void
}) {
  const [subject, setSubject] = useState(item.subject)
  const [body, setBody] = useState(item.body)
  const isSent = item.approval_status === 'sent'

  return (
    <article className="rounded-md border border-mist bg-white p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-semibold text-ink">
              {item.company_name || `Company #${item.company_id}`}
            </h3>
            {item.company_domain ? (
              <span className="font-mono text-xs text-graphite">{item.company_domain}</span>
            ) : null}
            {item.company_niche ? (
              <span className="rounded border border-mist bg-paper px-2 py-0.5 text-xs text-ink-secondary">
                {NICHE_LABELS[item.company_niche] ?? item.company_niche}
              </span>
            ) : null}
            {item.company_icp_tier ? (
              <span
                className={`rounded border px-2 py-0.5 text-xs font-medium ${tierBadgeClass(
                  item.company_icp_tier,
                )}`}
              >
                {TIER_LABELS[item.company_icp_tier]} ({item.company_fit_score ?? 0})
              </span>
            ) : null}
          </div>
          <p className="mt-1 text-xs text-graphite">
            To: {item.recipient_name ? `${item.recipient_name} ` : ''}
            &lt;{item.recipient_email}&gt; · Step {item.step_number}
          </p>
        </div>
        <span
          className={`rounded border px-2.5 py-0.5 text-xs font-medium ${statusBadgeClass(
            item.approval_status,
          )}`}
        >
          {item.approval_status.replaceAll('_', ' ')}
        </span>
      </div>

      {item.error_message ? (
        <p className="mt-3 rounded border border-danger/30 bg-danger/5 px-3 py-2 text-xs text-danger">
          {item.error_message}
        </p>
      ) : null}

      <div className="mt-4 space-y-3">
        <label className="block">
          <span className={labelClass}>Subject</span>
          <input
            className={inputClass}
            value={subject}
            disabled={isSent || busy}
            onChange={(e) => setSubject(e.target.value)}
          />
        </label>
        <label className="block">
          <span className={labelClass}>Body</span>
          <textarea
            className="min-h-36 w-full rounded-md border border-mist bg-paper px-3 py-2 text-sm leading-relaxed text-ink outline-none focus:border-forest"
            value={body}
            disabled={isSent || busy}
            onChange={(e) => setBody(e.target.value)}
          />
        </label>
      </div>

      {!isSent ? (
        <div className="mt-4 flex flex-wrap items-center justify-end gap-2">
          {item.approval_status !== 'pending_review' ? (
            <Button
              type="button"
              variant="secondary"
              size="sm"
              loading={busy}
              onClick={() =>
                onSave(item.id, {
                  subject: subject.trim(),
                  body: body.trim(),
                  approval_status: 'pending_review',
                })
              }
            >
              Move to Pending
            </Button>
          ) : null}
          {item.approval_status !== 'rejected' ? (
            <Button
              type="button"
              variant="danger"
              size="sm"
              loading={busy}
              onClick={() =>
                onSave(item.id, {
                  subject: subject.trim(),
                  body: body.trim(),
                  approval_status: 'rejected',
                })
              }
            >
              Reject
            </Button>
          ) : null}
          <Button
            type="button"
            variant="primary"
            size="sm"
            loading={busy}
            onClick={() =>
              onSave(item.id, {
                subject: subject.trim(),
                body: body.trim(),
                approval_status: 'approved',
              })
            }
          >
            Save &amp; Approve
          </Button>
        </div>
      ) : (
        <p className="mt-3 text-xs text-graphite">
          Sent {item.sent_at ? new Date(item.sent_at).toLocaleString() : '—'}
        </p>
      )}
    </article>
  )
}

export function AdminSdrPage() {
  const token = useAuthStore((s) => s.admin?.token)
  const qc = useQueryClient()

  const [activeTab, setActiveTab] = useState<SdrTab>('prospects')
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  // Prospects filters & detail state
  const [importOpen, setImportOpen] = useState(false)
  const [importMode, setImportMode] = useState<ImportMode>('single')
  const [searchQ, setSearchQ] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [countryFilter, setCountryFilter] = useState('')
  const [nicheFilter, setNicheFilter] = useState('')
  const [tierFilter, setTierFilter] = useState('')
  const [page, setPage] = useState(1)
  const [detailCompanyId, setDetailCompanyId] = useState<number | null>(null)

  // Single import form state
  const [impName, setImpName] = useState('')
  const [impWebsite, setImpWebsite] = useState('')
  const [impCountry, setImpCountry] = useState<SdrCountry>('US')
  const [impNiche, setImpNiche] = useState<SdrNiche>('it_tech')
  const [impContactName, setImpContactName] = useState('')
  const [impContactTitle, setImpContactTitle] = useState('')
  const [impContactEmail, setImpContactEmail] = useState('')
  const [csvText, setCsvText] = useState('')

  // Queue state
  const [queueFilter, setQueueFilter] = useState<SdrQueueApprovalStatus | 'all'>('pending_review')
  const [queuePage, setQueuePage] = useState(1)

  // Suppression form state
  const [supEmail, setSupEmail] = useState('')
  const [supDomain, setSupDomain] = useState('')
  const [supReason, setSupReason] = useState<SdrSuppressionReason>('manual_block')

  const overviewQuery = useQuery({
    queryKey: ['admin', 'sdr', 'overview'],
    queryFn: () => getSdrOverview(token!),
    enabled: Boolean(token),
  })

  const companiesQuery = useQuery({
    queryKey: [
      'admin',
      'sdr',
      'companies',
      { searchQ, statusFilter, countryFilter, nicheFilter, tierFilter, page },
    ],
    queryFn: () =>
      listSdrCompanies(
        {
          q: searchQ.trim() || undefined,
          status: statusFilter || undefined,
          country: countryFilter || undefined,
          niche: nicheFilter || undefined,
          icp_tier: tierFilter || undefined,
          page,
          page_size: 20,
        },
        token!,
      ),
    enabled: Boolean(token) && activeTab === 'prospects',
  })

  const companyDetailQuery = useQuery({
    queryKey: ['admin', 'sdr', 'company', detailCompanyId],
    queryFn: () => getSdrCompanyDetail(detailCompanyId!, token!),
    enabled: Boolean(token) && detailCompanyId !== null,
  })

  const queueQuery = useQuery({
    queryKey: ['admin', 'sdr', 'queue', { queueFilter, queuePage }],
    queryFn: () =>
      listSdrQueue(
        {
          approval_status: queueFilter === 'all' ? undefined : queueFilter,
          page: queuePage,
          page_size: 20,
        },
        token!,
      ),
    enabled: Boolean(token) && activeTab === 'queue',
  })

  const suppressionsQuery = useQuery({
    queryKey: ['admin', 'sdr', 'suppressions'],
    queryFn: () => listSdrSuppressions(token!),
    enabled: Boolean(token) && activeTab === 'suppressions',
  })

  function invalidateSdrAll() {
    void qc.invalidateQueries({ queryKey: ['admin', 'sdr'] })
  }

  const seedMutation = useMutation({
    mutationFn: () => seedSdrCatalog(token!),
    onSuccess: (res) => {
      setError(null)
      setNotice(
        `Starter catalog: ${res.imported} imported, ${res.duplicates_skipped} duplicates, ${res.suppressed_skipped} suppressed.`,
      )
      invalidateSdrAll()
    },
    onError: (err) => {
      setNotice(null)
      setError(errorMessage(err, 'Could not load starter catalog.'))
    },
  })

  const importMutation = useMutation({
    mutationFn: () => {
      if (importMode === 'csv') {
        return importSdrAgencies({ csv_text: csvText.trim() }, token!)
      }
      return importSdrAgencies(
        {
          records: [
            {
              name: impName.trim(),
              website_url: impWebsite.trim(),
              country: impCountry,
              niche: impNiche,
              contact_name: impContactName.trim() || undefined,
              contact_title: impContactTitle.trim() || undefined,
              contact_email: impContactEmail.trim() || undefined,
            },
          ],
        },
        token!,
      )
    },
    onSuccess: (res) => {
      setError(null)
      setNotice(
        `Imported ${res.imported} agency(s). Skipped: ${res.duplicates_skipped} duplicates, ${res.suppressed_skipped} suppressed, ${res.invalid_skipped} invalid.`,
      )
      setImpName('')
      setImpWebsite('')
      setImpContactName('')
      setImpContactTitle('')
      setImpContactEmail('')
      setCsvText('')
      setImportOpen(false)
      setPage(1)
      invalidateSdrAll()
    },
    onError: (err) => {
      setNotice(null)
      setError(errorMessage(err, 'Could not import agencies.'))
    },
  })

  const researchMutation = useMutation({
    mutationFn: (companyIds?: number[]) =>
      runSdrResearch(companyIds ? { company_ids: companyIds } : { limit: 10 }, token!),
    onSuccess: (res) => {
      setError(null)
      setNotice(`Researched and scored ${res.researched} agency(s).`)
      invalidateSdrAll()
    },
    onError: (err) => {
      setNotice(null)
      setError(errorMessage(err, 'Research batch failed.'))
    },
  })

  const draftMutation = useMutation({
    mutationFn: (companyIds?: number[]) =>
      generateSdrDrafts(companyIds ? { company_ids: companyIds } : { limit: 10 }, token!),
    onSuccess: (res) => {
      setError(null)
      const noEmail = res.skipped_no_email.length
      const extra = noEmail ? ` (${noEmail} skipped — no valid public email)` : ''
      setNotice(`Generated ${res.generated} draft(s) into Pending Review${extra}.`)
      invalidateSdrAll()
    },
    onError: (err) => {
      setNotice(null)
      setError(errorMessage(err, 'Could not generate AI drafts.'))
    },
  })

  const sendApprovedMutation = useMutation({
    mutationFn: () => sendApprovedSdrBatch({ limit: 25 }, token!),
    onSuccess: (res) => {
      setError(null)
      setNotice(
        `Sent ${res.sent} email(s), failed ${res.failed}, skipped suppressed ${res.skipped_suppressed}. Today: ${res.sent_today}/${res.daily_limit}.`,
      )
      invalidateSdrAll()
    },
    onError: (err) => {
      setNotice(null)
      setError(errorMessage(err, 'Could not send approved batch.'))
    },
  })

  const updateQueueMutation = useMutation({
    mutationFn: ({
      itemId,
      payload,
    }: {
      itemId: number
      payload: {
        subject?: string
        body?: string
        approval_status: 'pending_review' | 'approved' | 'rejected'
      }
    }) => updateSdrQueueItem(itemId, payload, token!),
    onSuccess: (updated) => {
      setError(null)
      setNotice(
        `Draft #${updated.id} for ${updated.company_name || updated.recipient_email} marked ${updated.approval_status.replaceAll('_', ' ')}.`,
      )
      invalidateSdrAll()
    },
    onError: (err) => {
      setNotice(null)
      setError(errorMessage(err, 'Could not update draft.'))
    },
  })

  const addSuppressionMutation = useMutation({
    mutationFn: () =>
      addSdrSuppression(
        {
          email: supEmail.trim() || undefined,
          domain: supDomain.trim() || undefined,
          reason: supReason,
        },
        token!,
      ),
    onSuccess: () => {
      setError(null)
      setNotice('Added suppression rule.')
      setSupEmail('')
      setSupDomain('')
      invalidateSdrAll()
    },
    onError: (err) => {
      setNotice(null)
      setError(errorMessage(err, 'Could not add suppression entry.'))
    },
  })

  const removeSuppressionMutation = useMutation({
    mutationFn: (id: number) => deleteSdrSuppression(id, token!),
    onSuccess: () => {
      setError(null)
      setNotice('Removed suppression rule.')
      invalidateSdrAll()
    },
    onError: (err) => {
      setNotice(null)
      setError(errorMessage(err, 'Could not remove suppression entry.'))
    },
  })

  const ov = overviewQuery.data
  const companiesData = companiesQuery.data
  const totalCompanyPages = companiesData
    ? Math.max(1, Math.ceil(companiesData.total / companiesData.page_size))
    : 1
  const queueData = queueQuery.data
  const totalQueuePages = queueData
    ? Math.max(1, Math.ceil(queueData.total / queueData.page_size))
    : 1

  return (
    <div>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-[1.5rem] font-semibold tracking-[-0.025em] text-ink">
            AI SDR Acquisition Engine
          </h1>
          <p className="mt-1 max-w-2xl text-[0.9375rem] text-graphite">
            Discover staffing &amp; recruiting agencies, score ICP fit from public websites, review
            Gemini AI outreach drafts, and send approved pitches within daily safety caps.
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            loading={seedMutation.isPending}
            onClick={() => seedMutation.mutate()}
          >
            Load Starter Catalog
          </Button>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            loading={researchMutation.isPending}
            onClick={() => researchMutation.mutate(undefined)}
          >
            Research Discovered
          </Button>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            loading={draftMutation.isPending}
            onClick={() => draftMutation.mutate(undefined)}
          >
            Generate AI Drafts
          </Button>
          <Button
            type="button"
            variant="primary"
            size="sm"
            loading={sendApprovedMutation.isPending}
            disabled={!ov || ov.approved === 0 || ov.remaining_today <= 0}
            onClick={() => {
              const count = ov?.approved ?? 0
              if (
                window.confirm(
                  `Send up to ${Math.min(count, ov?.remaining_today ?? 0)} approved outreach email(s) now?`,
                )
              ) {
                sendApprovedMutation.mutate()
              }
            }}
          >
            Send Approved Batch
          </Button>
        </div>
      </div>

      {/* Top Summary Strip */}
      <div className="mt-6 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <div className="rounded-md border border-mist bg-white px-4 py-3">
          <p className="text-xs font-medium uppercase tracking-wide text-ink-secondary">
            Total Agencies
          </p>
          <p className="mt-1 text-xl font-semibold text-ink">{ov?.total_companies ?? '—'}</p>
        </div>
        <div className="rounded-md border border-mist bg-white px-4 py-3">
          <p className="text-xs font-medium uppercase tracking-wide text-ink-secondary">
            Researched
          </p>
          <p className="mt-1 text-xl font-semibold text-ink">{ov?.researched ?? '—'}</p>
        </div>
        <div className="rounded-md border border-mist bg-white px-4 py-3">
          <p className="text-xs font-medium uppercase tracking-wide text-ink-secondary">
            Pending Review
          </p>
          <p className="mt-1 text-xl font-semibold text-amber-700">{ov?.pending_review ?? '—'}</p>
        </div>
        <div className="rounded-md border border-mist bg-white px-4 py-3">
          <p className="text-xs font-medium uppercase tracking-wide text-ink-secondary">Approved</p>
          <p className="mt-1 text-xl font-semibold text-forest">{ov?.approved ?? '—'}</p>
        </div>
        <div className="rounded-md border border-mist bg-white px-4 py-3">
          <p className="text-xs font-medium uppercase tracking-wide text-ink-secondary">
            Sent Today
          </p>
          <p className="mt-1 text-xl font-semibold text-ink">
            {ov ? `${ov.sent_today} / ${ov.daily_limit}` : '—'}
          </p>
        </div>
        <div className="rounded-md border border-mist bg-white px-4 py-3">
          <p className="text-xs font-medium uppercase tracking-wide text-ink-secondary">
            Suppressed
          </p>
          <p className="mt-1 text-xl font-semibold text-danger">{ov?.suppressed ?? '—'}</p>
        </div>
      </div>

      {notice ? (
        <div className="mt-4 rounded-md border border-forest/30 bg-forest/5 px-4 py-2.5 text-sm text-forest">
          {notice}
        </div>
      ) : null}
      {error ? (
        <div className="mt-4 rounded-md border border-danger/30 bg-danger/5 px-4 py-2.5 text-sm text-danger">
          {error}
        </div>
      ) : null}

      {/* Sub-tabs */}
      <div className="mt-6 flex flex-wrap gap-2 border-b border-mist pb-3">
        <button
          type="button"
          onClick={() => setActiveTab('prospects')}
          className={`rounded-md px-3.5 py-2 text-sm font-medium ${
            activeTab === 'prospects'
              ? 'bg-paper-warm text-ink'
              : 'text-graphite hover:bg-paper-warm hover:text-ink'
          }`}
        >
          Prospects &amp; Discovery
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('queue')}
          className={`rounded-md px-3.5 py-2 text-sm font-medium ${
            activeTab === 'queue'
              ? 'bg-paper-warm text-ink'
              : 'text-graphite hover:bg-paper-warm hover:text-ink'
          }`}
        >
          Approval Queue{ov && ov.pending_review > 0 ? ` (${ov.pending_review})` : ''}
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('suppressions')}
          className={`rounded-md px-3.5 py-2 text-sm font-medium ${
            activeTab === 'suppressions'
              ? 'bg-paper-warm text-ink'
              : 'text-graphite hover:bg-paper-warm hover:text-ink'
          }`}
        >
          Suppression List{ov && ov.suppression_entries > 0 ? ` (${ov.suppression_entries})` : ''}
        </button>
      </div>

      {/* Tab 1: Prospects & Discovery */}
      {activeTab === 'prospects' ? (
        <div className="mt-6 space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <input
                type="search"
                value={searchQ}
                onChange={(e) => {
                  setSearchQ(e.target.value)
                  setPage(1)
                }}
                placeholder="Search agency or domain…"
                className="h-9 w-56 rounded-md border border-mist bg-white px-3 text-sm text-ink outline-none focus:border-forest"
              />
              <select
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value)
                  setPage(1)
                }}
                className="h-9 rounded-md border border-mist bg-white px-2.5 text-sm text-ink"
              >
                <option value="">All statuses</option>
                <option value="discovered">Discovered</option>
                <option value="researched">Researched</option>
                <option value="queued">Queued</option>
                <option value="contacted">Contacted</option>
                <option value="replied">Replied</option>
                <option value="converted">Converted</option>
                <option value="suppressed">Suppressed</option>
              </select>
              <select
                value={countryFilter}
                onChange={(e) => {
                  setCountryFilter(e.target.value)
                  setPage(1)
                }}
                className="h-9 rounded-md border border-mist bg-white px-2.5 text-sm text-ink"
              >
                <option value="">All countries</option>
                <option value="US">US</option>
                <option value="UK">UK</option>
                <option value="IN">IN</option>
                <option value="OTHER">Other</option>
              </select>
              <select
                value={nicheFilter}
                onChange={(e) => {
                  setNicheFilter(e.target.value)
                  setPage(1)
                }}
                className="h-9 rounded-md border border-mist bg-white px-2.5 text-sm text-ink"
              >
                <option value="">All niches</option>
                <option value="it_tech">IT &amp; Tech</option>
                <option value="healthcare">Healthcare</option>
                <option value="finance">Finance</option>
                <option value="engineering">Engineering</option>
                <option value="federal">Federal</option>
                <option value="general">General</option>
              </select>
              <select
                value={tierFilter}
                onChange={(e) => {
                  setTierFilter(e.target.value)
                  setPage(1)
                }}
                className="h-9 rounded-md border border-mist bg-white px-2.5 text-sm text-ink"
              >
                <option value="">All tiers</option>
                <option value="tier_1">Tier 1</option>
                <option value="tier_2">Tier 2</option>
                <option value="skip">Skip</option>
              </select>
            </div>

            <Button
              type="button"
              variant="primary"
              size="sm"
              onClick={() => setImportOpen((v) => !v)}
            >
              {importOpen ? 'Close Import' : '+ Import Agencies'}
            </Button>
          </div>

          {importOpen ? (
            <div className="rounded-md border border-mist bg-white p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-ink">Import Staffing Agencies</h2>
                <div className="flex gap-2">
                  <Button
                    type="button"
                    variant={importMode === 'single' ? 'primary' : 'secondary'}
                    size="sm"
                    onClick={() => setImportMode('single')}
                  >
                    Quick Add
                  </Button>
                  <Button
                    type="button"
                    variant={importMode === 'csv' ? 'primary' : 'secondary'}
                    size="sm"
                    onClick={() => setImportMode('csv')}
                  >
                    Paste CSV
                  </Button>
                </div>
              </div>

              {importMode === 'single' ? (
                <form
                  className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4"
                  onSubmit={(e) => {
                    e.preventDefault()
                    importMutation.mutate()
                  }}
                >
                  <label className="block">
                    <span className={labelClass}>Agency Name *</span>
                    <input
                      required
                      value={impName}
                      onChange={(e) => setImpName(e.target.value)}
                      placeholder="Acme IT Staffing"
                      className={inputClass}
                    />
                  </label>
                  <label className="block">
                    <span className={labelClass}>Website URL *</span>
                    <input
                      required
                      value={impWebsite}
                      onChange={(e) => setImpWebsite(e.target.value)}
                      placeholder="https://acmestaffing.com"
                      className={inputClass}
                    />
                  </label>
                  <label className="block">
                    <span className={labelClass}>Country</span>
                    <select
                      value={impCountry}
                      onChange={(e) => setImpCountry(e.target.value as SdrCountry)}
                      className={inputClass}
                    >
                      <option value="US">US</option>
                      <option value="UK">UK</option>
                      <option value="IN">IN</option>
                      <option value="OTHER">Other</option>
                    </select>
                  </label>
                  <label className="block">
                    <span className={labelClass}>Niche</span>
                    <select
                      value={impNiche}
                      onChange={(e) => setImpNiche(e.target.value as SdrNiche)}
                      className={inputClass}
                    >
                      <option value="it_tech">IT &amp; Tech</option>
                      <option value="healthcare">Healthcare</option>
                      <option value="finance">Finance</option>
                      <option value="engineering">Engineering</option>
                      <option value="federal">Federal</option>
                      <option value="general">General</option>
                    </select>
                  </label>
                  <label className="block">
                    <span className={labelClass}>Contact Name</span>
                    <input
                      value={impContactName}
                      onChange={(e) => setImpContactName(e.target.value)}
                      placeholder="Jane Doe"
                      className={inputClass}
                    />
                  </label>
                  <label className="block">
                    <span className={labelClass}>Contact Title</span>
                    <input
                      value={impContactTitle}
                      onChange={(e) => setImpContactTitle(e.target.value)}
                      placeholder="Managing Partner"
                      className={inputClass}
                    />
                  </label>
                  <label className="block sm:col-span-2">
                    <span className={labelClass}>Contact Email</span>
                    <input
                      type="email"
                      value={impContactEmail}
                      onChange={(e) => setImpContactEmail(e.target.value)}
                      placeholder="jane@acmestaffing.com"
                      className={inputClass}
                    />
                  </label>
                  <div className="sm:col-span-2 lg:col-span-4 flex justify-end">
                    <Button
                      type="submit"
                      variant="primary"
                      size="sm"
                      loading={importMutation.isPending}
                    >
                      Import Agency
                    </Button>
                  </div>
                </form>
              ) : (
                <form
                  className="mt-4 space-y-3"
                  onSubmit={(e) => {
                    e.preventDefault()
                    importMutation.mutate()
                  }}
                >
                  <label className="block">
                    <span className={labelClass}>
                      CSV (name,website_url,country,niche,contact_name,contact_title,contact_email)
                    </span>
                    <textarea
                      required
                      value={csvText}
                      onChange={(e) => setCsvText(e.target.value)}
                      placeholder={
                        'name,website_url,country,niche,contact_name,contact_title,contact_email\nAcme Staffing,https://acmestaffing.com,US,it_tech,Jane Doe,CEO,jane@acmestaffing.com'
                      }
                      className="min-h-32 w-full rounded-md border border-mist bg-paper p-3 font-mono text-xs text-ink outline-none focus:border-forest"
                    />
                  </label>
                  <div className="flex justify-end">
                    <Button
                      type="submit"
                      variant="primary"
                      size="sm"
                      loading={importMutation.isPending}
                    >
                      Import CSV
                    </Button>
                  </div>
                </form>
              )}
            </div>
          ) : null}

          {companiesQuery.isLoading ? (
            <p className="py-8 text-sm text-graphite">Loading prospects…</p>
          ) : companiesQuery.isError ? (
            <div className="rounded-md border border-danger/30 bg-danger/5 px-4 py-3 text-sm text-danger">
              Could not load SDR prospects.
            </div>
          ) : !companiesData?.items.length ? (
            <div className="rounded-md border border-mist bg-white px-4 py-10 text-center text-sm text-graphite">
              No staffing agencies found. Click <strong>Load Starter Catalog</strong> or{' '}
              <strong>+ Import Agencies</strong> to begin.
            </div>
          ) : (
            <>
              <div className="overflow-x-auto rounded-md border border-mist bg-white">
                <table className="w-full min-w-[58rem] border-collapse text-left text-sm">
                  <thead>
                    <tr className="border-b border-mist bg-paper">
                      <th className="px-4 py-3 font-medium text-ink-secondary">Agency</th>
                      <th className="px-4 py-3 font-medium text-ink-secondary">Country</th>
                      <th className="px-4 py-3 font-medium text-ink-secondary">Niche</th>
                      <th className="px-4 py-3 font-medium text-ink-secondary">Fit / Tier</th>
                      <th className="px-4 py-3 font-medium text-ink-secondary">Primary Contact</th>
                      <th className="px-4 py-3 font-medium text-ink-secondary">Status</th>
                      <th className="px-4 py-3 font-medium text-ink-secondary">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-mist">
                    {companiesData.items.map((row: SdrCompany) => (
                      <tr key={row.id} className="align-top">
                        <td className="px-4 py-3">
                          <p className="font-medium text-ink">{row.name}</p>
                          <a
                            href={row.website_url}
                            target="_blank"
                            rel="noreferrer"
                            className="font-mono text-xs text-forest hover:underline"
                          >
                            {row.domain}
                          </a>
                        </td>
                        <td className="px-4 py-3 text-graphite">{row.country}</td>
                        <td className="px-4 py-3">
                          <span className="rounded border border-mist bg-paper px-2 py-0.5 text-xs text-ink-secondary">
                            {NICHE_LABELS[row.niche] ?? row.niche}
                          </span>
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex items-center gap-2">
                            <span className="font-semibold text-ink">{row.fit_score}</span>
                            <span
                              className={`rounded border px-2 py-0.5 text-xs font-medium ${tierBadgeClass(
                                row.icp_tier,
                              )}`}
                            >
                              {TIER_LABELS[row.icp_tier]}
                            </span>
                          </div>
                        </td>
                        <td className="px-4 py-3 text-xs text-graphite">
                          {row.primary_contact ? (
                            <>
                              <p className="font-medium text-ink">{row.primary_contact.full_name}</p>
                              <p>{row.primary_contact.email || row.primary_contact.title || '—'}</p>
                            </>
                          ) : (
                            '—'
                          )}
                        </td>
                        <td className="px-4 py-3">
                          <span
                            className={`rounded border px-2 py-0.5 text-xs font-medium ${statusBadgeClass(
                              row.status,
                            )}`}
                          >
                            {row.status}
                          </span>
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex flex-wrap gap-1.5">
                            <Button
                              type="button"
                              variant="secondary"
                              size="sm"
                              loading={researchMutation.isPending}
                              onClick={() => researchMutation.mutate([row.id])}
                            >
                              Research
                            </Button>
                            <Button
                              type="button"
                              variant="secondary"
                              size="sm"
                              loading={draftMutation.isPending}
                              disabled={!row.primary_contact?.email || row.status === 'suppressed'}
                              onClick={() => draftMutation.mutate([row.id])}
                            >
                              Draft Pitch
                            </Button>
                            <Button
                              type="button"
                              variant="ghost"
                              size="sm"
                              onClick={() => setDetailCompanyId(row.id)}
                            >
                              View Details
                            </Button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {totalCompanyPages > 1 ? (
                <div className="flex items-center justify-between text-sm text-graphite">
                  <span>
                    Page {companiesData.page} of {totalCompanyPages} ({companiesData.total} agencies)
                  </span>
                  <div className="flex gap-2">
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      disabled={page <= 1}
                      onClick={() => setPage((p) => Math.max(1, p - 1))}
                    >
                      Previous
                    </Button>
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      disabled={page >= totalCompanyPages}
                      onClick={() => setPage((p) => p + 1)}
                    >
                      Next
                    </Button>
                  </div>
                </div>
              ) : null}
            </>
          )}
        </div>
      ) : null}

      {/* Tab 2: Approval Queue */}
      {activeTab === 'queue' ? (
        <div className="mt-6 space-y-5">
          <div className="flex flex-wrap gap-2">
            {(
              [
                ['pending_review', 'Pending Review'],
                ['approved', 'Approved'],
                ['rejected', 'Rejected'],
                ['sent', 'Sent'],
                ['failed', 'Failed'],
                ['all', 'All'],
              ] as const
            ).map(([val, label]) => (
              <button
                key={val}
                type="button"
                onClick={() => {
                  setQueueFilter(val)
                  setQueuePage(1)
                }}
                className={`rounded-full border px-3 py-1 text-xs font-medium ${
                  queueFilter === val
                    ? 'border-forest bg-forest/10 text-forest'
                    : 'border-mist bg-white text-graphite hover:bg-paper'
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          {queueQuery.isLoading ? (
            <p className="py-8 text-sm text-graphite">Loading outreach queue…</p>
          ) : queueQuery.isError ? (
            <div className="rounded-md border border-danger/30 bg-danger/5 px-4 py-3 text-sm text-danger">
              Could not load approval queue.
            </div>
          ) : !queueData?.items.length ? (
            <div className="rounded-md border border-mist bg-white px-4 py-10 text-center text-sm text-graphite">
              No outreach items in this status. Generate drafts from researched agencies to review
              them here.
            </div>
          ) : (
            <>
              <div className="space-y-4">
                {queueData.items.map((item) => (
                  <QueueReviewCard
                    key={`${item.id}-${item.updated_at ?? ''}`}
                    item={item}
                    busy={updateQueueMutation.isPending}
                    onSave={(itemId, payload) =>
                      updateQueueMutation.mutate({ itemId, payload })
                    }
                  />
                ))}
              </div>
              {totalQueuePages > 1 ? (
                <div className="flex items-center justify-between text-sm text-graphite">
                  <span>
                    Page {queueData.page} of {totalQueuePages} ({queueData.total} items)
                  </span>
                  <div className="flex gap-2">
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      disabled={queuePage <= 1}
                      onClick={() => setQueuePage((p) => Math.max(1, p - 1))}
                    >
                      Previous
                    </Button>
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      disabled={queuePage >= totalQueuePages}
                      onClick={() => setQueuePage((p) => p + 1)}
                    >
                      Next
                    </Button>
                  </div>
                </div>
              ) : null}
            </>
          )}
        </div>
      ) : null}

      {/* Tab 3: Suppression List */}
      {activeTab === 'suppressions' ? (
        <div className="mt-6 space-y-6">
          <form
            className="rounded-md border border-mist bg-white p-5"
            onSubmit={(e) => {
              e.preventDefault()
              addSuppressionMutation.mutate()
            }}
          >
            <h2 className="text-sm font-semibold text-ink">Add Suppression Rule</h2>
            <p className="mt-1 text-xs text-graphite">
              Block an email address or root domain from discovery, drafting, and outbound sending.
              Existing OpportunityPedia customers are blocked automatically.
            </p>
            <div className="mt-4 grid gap-3 sm:grid-cols-3">
              <label className="block">
                <span className={labelClass}>Email (optional)</span>
                <input
                  type="email"
                  value={supEmail}
                  onChange={(e) => setSupEmail(e.target.value)}
                  placeholder="person@agency.com"
                  className={inputClass}
                />
              </label>
              <label className="block">
                <span className={labelClass}>Domain (optional)</span>
                <input
                  value={supDomain}
                  onChange={(e) => setSupDomain(e.target.value)}
                  placeholder="agency.com"
                  className={inputClass}
                />
              </label>
              <label className="block">
                <span className={labelClass}>Reason</span>
                <select
                  value={supReason}
                  onChange={(e) => setSupReason(e.target.value as SdrSuppressionReason)}
                  className={inputClass}
                >
                  <option value="manual_block">Manual block</option>
                  <option value="unsubscribed">Unsubscribed</option>
                  <option value="bounced">Bounced</option>
                  <option value="existing_customer">Existing customer</option>
                </select>
              </label>
            </div>
            <div className="mt-4 flex justify-end">
              <Button
                type="submit"
                variant="primary"
                size="sm"
                loading={addSuppressionMutation.isPending}
                disabled={!supEmail.trim() && !supDomain.trim()}
              >
                Add to Suppression List
              </Button>
            </div>
          </form>

          {suppressionsQuery.isLoading ? (
            <p className="text-sm text-graphite">Loading suppression list…</p>
          ) : !suppressionsQuery.data?.length ? (
            <div className="rounded-md border border-mist bg-white px-4 py-8 text-center text-sm text-graphite">
              No manual suppression rules added yet.
            </div>
          ) : (
            <div className="overflow-x-auto rounded-md border border-mist bg-white">
              <table className="w-full border-collapse text-left text-sm">
                <thead>
                  <tr className="border-b border-mist bg-paper">
                    <th className="px-4 py-3 font-medium text-ink-secondary">Email</th>
                    <th className="px-4 py-3 font-medium text-ink-secondary">Domain</th>
                    <th className="px-4 py-3 font-medium text-ink-secondary">Reason</th>
                    <th className="px-4 py-3 font-medium text-ink-secondary">Added</th>
                    <th className="px-4 py-3 font-medium text-ink-secondary">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-mist">
                  {suppressionsQuery.data.map((entry) => (
                    <tr key={entry.id}>
                      <td className="px-4 py-3 font-mono text-xs text-ink">
                        {entry.email || '—'}
                      </td>
                      <td className="px-4 py-3 font-mono text-xs text-ink">
                        {entry.domain || '—'}
                      </td>
                      <td className="px-4 py-3 text-xs text-graphite">
                        {entry.reason.replaceAll('_', ' ')}
                      </td>
                      <td className="px-4 py-3 text-xs text-graphite">
                        {entry.created_at ? new Date(entry.created_at).toLocaleDateString() : '—'}
                      </td>
                      <td className="px-4 py-3">
                        <Button
                          type="button"
                          variant="secondary"
                          size="sm"
                          loading={removeSuppressionMutation.isPending}
                          onClick={() => removeSuppressionMutation.mutate(entry.id)}
                        >
                          Remove
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : null}

      {/* Agency Detail Modal */}
      {detailCompanyId !== null ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-end bg-black/30"
          role="dialog"
          aria-modal="true"
        >
          <div className="h-full w-full max-w-xl overflow-y-auto border-l border-mist bg-white p-6 shadow-xl">
            <div className="flex items-start justify-between gap-3 border-b border-mist pb-4">
              <div>
                <p className="text-xs font-medium uppercase tracking-wide text-forest">
                  Agency Research Details
                </p>
                <h2 className="mt-1 text-lg font-semibold text-ink">
                  {companyDetailQuery.data?.company.name || `Company #${detailCompanyId}`}
                </h2>
                {companyDetailQuery.data?.company.website_url ? (
                  <a
                    href={companyDetailQuery.data.company.website_url}
                    target="_blank"
                    rel="noreferrer"
                    className="font-mono text-xs text-forest hover:underline"
                  >
                    {companyDetailQuery.data.company.website_url}
                  </a>
                ) : null}
              </div>
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => setDetailCompanyId(null)}
              >
                Close
              </Button>
            </div>

            {companyDetailQuery.isLoading ? (
              <p className="mt-6 text-sm text-graphite">Loading company research…</p>
            ) : companyDetailQuery.isError || !companyDetailQuery.data ? (
              <p className="mt-6 text-sm text-danger">Could not load agency details.</p>
            ) : (
              <div className="mt-5 space-y-6">
                <div className="grid grid-cols-2 gap-3 rounded-md border border-mist bg-paper p-4 text-sm">
                  <div>
                    <p className="text-xs text-ink-secondary">ICP Fit Score</p>
                    <p className="font-semibold text-ink">
                      {companyDetailQuery.data.company.fit_score} / 100 (
                      {TIER_LABELS[companyDetailQuery.data.company.icp_tier]})
                    </p>
                  </div>
                  <div>
                    <p className="text-xs text-ink-secondary">Country &amp; Niche</p>
                    <p className="font-medium text-ink">
                      {companyDetailQuery.data.company.country} ·{' '}
                      {NICHE_LABELS[companyDetailQuery.data.company.niche]}
                    </p>
                  </div>
                  <div>
                    <p className="text-xs text-ink-secondary">Status</p>
                    <p className="font-medium text-ink">{companyDetailQuery.data.company.status}</p>
                  </div>
                  <div>
                    <p className="text-xs text-ink-secondary">Researched</p>
                    <p className="text-ink">
                      {companyDetailQuery.data.company.researched_at
                        ? new Date(companyDetailQuery.data.company.researched_at).toLocaleString()
                        : 'Not yet'}
                    </p>
                  </div>
                </div>

                <div>
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-secondary">
                    Summary
                  </h3>
                  <p className="mt-1.5 text-sm leading-relaxed text-ink">
                    {companyDetailQuery.data.company.summary || 'No summary captured yet.'}
                  </p>
                </div>

                <div>
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-secondary">
                    Hiring Focus
                  </h3>
                  <p className="mt-1.5 text-sm text-ink">
                    {companyDetailQuery.data.company.hiring_focus || '—'}
                  </p>
                </div>

                <div>
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-secondary">
                    Extracted Contacts ({companyDetailQuery.data.contacts.length})
                  </h3>
                  {!companyDetailQuery.data.contacts.length ? (
                    <p className="mt-2 text-sm text-graphite">No public contacts extracted yet.</p>
                  ) : (
                    <ul className="mt-2 divide-y divide-mist rounded-md border border-mist">
                      {companyDetailQuery.data.contacts.map((c) => (
                        <li key={c.id} className="px-3 py-2.5 text-sm">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-medium text-ink">
                              {c.full_name}
                              {c.is_primary ? (
                                <span className="ml-2 text-xs text-forest">Primary</span>
                              ) : null}
                            </span>
                            <span className="text-xs text-graphite">
                              {c.email_confidence.replaceAll('_', ' ')}
                            </span>
                          </div>
                          <p className="text-xs text-graphite">
                            {c.title ? `${c.title} · ` : ''}
                            {c.email || 'No email'}
                          </p>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div>
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-secondary">
                    Outreach Queue History ({companyDetailQuery.data.queue.length})
                  </h3>
                  {!companyDetailQuery.data.queue.length ? (
                    <p className="mt-2 text-sm text-graphite">No drafts queued yet.</p>
                  ) : (
                    <ul className="mt-2 space-y-2">
                      {companyDetailQuery.data.queue.map((q) => (
                        <li key={q.id} className="rounded-md border border-mist bg-paper p-3 text-sm">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-medium text-ink">{q.subject}</span>
                            <span
                              className={`rounded border px-2 py-0.5 text-xs ${statusBadgeClass(
                                q.approval_status,
                              )}`}
                            >
                              {q.approval_status.replaceAll('_', ' ')}
                            </span>
                          </div>
                          <p className="mt-1 text-xs text-graphite">
                            To {q.recipient_email} · Step {q.step_number}
                          </p>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      ) : null}
    </div>
  )
}
