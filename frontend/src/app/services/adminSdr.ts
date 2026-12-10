import { api, ApiError } from '@/app/services/api'
import { useAuthStore } from '@/app/store/useAuthStore'

export type SdrCountry = 'US' | 'UK' | 'IN' | 'OTHER'
export type SdrNiche = 'it_tech' | 'healthcare' | 'finance' | 'engineering' | 'federal' | 'general'
export type SdrIcpTier = 'tier_1' | 'tier_2' | 'skip'
export type SdrCompanyStatus =
  | 'discovered'
  | 'researched'
  | 'queued'
  | 'contacted'
  | 'replied'
  | 'converted'
  | 'suppressed'
export type SdrQueueApprovalStatus = 'pending_review' | 'approved' | 'rejected' | 'sent' | 'failed'
export type SdrSuppressionReason = 'manual_block' | 'unsubscribed' | 'bounced' | 'existing_customer'

export interface SdrOverview {
  discovered: number
  researched: number
  queued: number
  contacted: number
  replied: number
  converted: number
  suppressed: number
  total_companies: number
  pending_review: number
  approved: number
  rejected: number
  sent: number
  failed: number
  suppression_entries: number
  sent_today: number
  daily_limit: number
  remaining_today: number
}

export interface SdrContactPreview {
  id: number
  full_name: string
  title?: string | null
  email?: string | null
  email_confidence: 'verified_public' | 'pattern_inferred' | 'unknown'
}

export interface SdrContact extends SdrContactPreview {
  company_id: number
  linkedin_url?: string | null
  is_primary: boolean
  created_at?: string | null
}

export interface SdrCompany {
  id: number
  name: string
  domain: string
  website_url: string
  country: SdrCountry
  city?: string | null
  niche: SdrNiche
  size_band?: string | null
  summary?: string | null
  hiring_focus?: string | null
  fit_score: number
  icp_tier: SdrIcpTier
  source_type: string
  status: SdrCompanyStatus
  researched_at?: string | null
  created_at?: string | null
  updated_at?: string | null
  primary_contact?: SdrContactPreview | null
}

export interface SdrQueueItem {
  id: number
  campaign_id?: number | null
  company_id: number
  contact_id?: number | null
  recipient_email: string
  recipient_name?: string | null
  step_number: number
  subject: string
  body: string
  approval_status: SdrQueueApprovalStatus
  reviewed_by?: number | null
  reviewed_at?: string | null
  sent_at?: string | null
  error_message?: string | null
  created_at?: string | null
  updated_at?: string | null
  company_name?: string | null
  company_domain?: string | null
  company_country?: SdrCountry | null
  company_niche?: SdrNiche | null
  company_icp_tier?: SdrIcpTier | null
  company_fit_score?: number
}

export interface SdrCompanyDetail {
  company: SdrCompany
  contacts: SdrContact[]
  queue: SdrQueueItem[]
}

export interface SdrPagedResponse<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface SdrCompanyListParams {
  status?: string
  country?: string
  niche?: string
  icp_tier?: string
  q?: string
  page?: number
  page_size?: number
}

export interface SdrImportRecord {
  name: string
  website_url: string
  country?: SdrCountry
  city?: string
  niche?: SdrNiche
  size_band?: string
  contact_name?: string
  contact_title?: string
  contact_email?: string
}

export interface SdrImportPayload {
  records?: SdrImportRecord[]
  csv_text?: string
}

export interface SdrImportResult {
  imported: number
  duplicates_skipped: number
  suppressed_skipped: number
  invalid_skipped: number
  items: SdrCompany[]
}

export interface SdrResearchResult {
  researched: number
  items: SdrCompany[]
}

export interface SdrGenerateDraftsResult {
  generated: number
  skipped_no_email: number[]
  skipped_suppressed: number[]
  skipped_existing: number[]
  generation_modes: Record<string, number>
  items: SdrQueueItem[]
}

export interface SdrQueueListParams {
  approval_status?: string
  company_id?: number
  page?: number
  page_size?: number
}

export interface SdrUpdateQueuePayload {
  subject?: string
  body?: string
  recipient_email?: string
  approval_status?: 'pending_review' | 'approved' | 'rejected'
}

export interface SdrSendApprovedResult {
  sent: number
  failed: number
  skipped_suppressed: number
  daily_limit: number
  sent_today: number
  remaining_today: number
  daily_limit_reached: boolean
  items: SdrQueueItem[]
}

export interface SdrSuppressionEntry {
  id: number
  email?: string | null
  domain?: string | null
  reason: SdrSuppressionReason
  created_by?: number | null
  created_at?: string | null
}

function adminHeaders(token?: string): Record<string, string> {
  const resolved = token ?? useAuthStore.getState().admin?.token
  if (!resolved) {
    throw new ApiError('Admin session expired. Sign in again to continue.', 401)
  }
  return { Authorization: `Bearer ${resolved}` }
}

export async function getSdrOverview(token?: string): Promise<SdrOverview> {
  const { data } = await api.get<SdrOverview>('/admin/sdr/overview', {
    headers: adminHeaders(token),
  })
  return data
}

export async function listSdrCompanies(
  params: SdrCompanyListParams = {},
  token?: string,
): Promise<SdrPagedResponse<SdrCompany>> {
  const { data } = await api.get<SdrPagedResponse<SdrCompany>>('/admin/sdr/companies', {
    headers: adminHeaders(token),
    params,
  })
  return data
}

export async function getSdrCompanyDetail(
  companyId: number,
  token?: string,
): Promise<SdrCompanyDetail> {
  const { data } = await api.get<SdrCompanyDetail>(`/admin/sdr/companies/${companyId}`, {
    headers: adminHeaders(token),
  })
  return data
}

export async function importSdrAgencies(
  payload: SdrImportPayload,
  token?: string,
): Promise<SdrImportResult> {
  const { data } = await api.post<SdrImportResult>('/admin/sdr/discover/import', payload, {
    headers: adminHeaders(token),
  })
  return data
}

export async function seedSdrCatalog(token?: string): Promise<SdrImportResult> {
  const { data } = await api.post<SdrImportResult>(
    '/admin/sdr/discover/seed',
    {},
    { headers: adminHeaders(token) },
  )
  return data
}

export async function runSdrResearch(
  payload: { company_ids?: number[]; limit?: number } = {},
  token?: string,
): Promise<SdrResearchResult> {
  const { data } = await api.post<SdrResearchResult>('/admin/sdr/research/run', payload, {
    headers: adminHeaders(token),
    timeout: 90_000,
  })
  return data
}

export async function generateSdrDrafts(
  payload: { company_ids?: number[]; limit?: number; campaign_id?: number; step_number?: number } = {},
  token?: string,
): Promise<SdrGenerateDraftsResult> {
  const { data } = await api.post<SdrGenerateDraftsResult>('/admin/sdr/drafts/generate', payload, {
    headers: adminHeaders(token),
    timeout: 120_000,
  })
  return data
}

export async function listSdrQueue(
  params: SdrQueueListParams = {},
  token?: string,
): Promise<SdrPagedResponse<SdrQueueItem>> {
  const { data } = await api.get<SdrPagedResponse<SdrQueueItem>>('/admin/sdr/queue', {
    headers: adminHeaders(token),
    params,
  })
  return data
}

export async function updateSdrQueueItem(
  itemId: number,
  payload: SdrUpdateQueuePayload,
  token?: string,
): Promise<SdrQueueItem> {
  const { data } = await api.patch<SdrQueueItem>(`/admin/sdr/queue/${itemId}`, payload, {
    headers: adminHeaders(token),
  })
  return data
}

export async function sendApprovedSdrBatch(
  payload: { limit?: number } = {},
  token?: string,
): Promise<SdrSendApprovedResult> {
  const { data } = await api.post<SdrSendApprovedResult>('/admin/sdr/queue/send-approved', payload, {
    headers: adminHeaders(token),
    timeout: 90_000,
  })
  return data
}

export async function listSdrSuppressions(token?: string): Promise<SdrSuppressionEntry[]> {
  const { data } = await api.get<{ items: SdrSuppressionEntry[] }>('/admin/sdr/suppressions', {
    headers: adminHeaders(token),
  })
  return data.items ?? []
}

export async function addSdrSuppression(
  payload: { email?: string; domain?: string; reason?: SdrSuppressionReason },
  token?: string,
): Promise<SdrSuppressionEntry> {
  const { data } = await api.post<SdrSuppressionEntry>('/admin/sdr/suppressions', payload, {
    headers: adminHeaders(token),
  })
  return data
}

export async function deleteSdrSuppression(
  id: number,
  token?: string,
): Promise<{ ok: boolean; id: number }> {
  const { data } = await api.delete<{ ok: boolean; id: number }>(
    `/admin/sdr/suppressions/${id}`,
    { headers: adminHeaders(token) },
  )
  return data
}
