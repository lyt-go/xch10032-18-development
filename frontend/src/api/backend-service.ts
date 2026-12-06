import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
  extra: Record<string, string> = {},
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action, ...extra }),
  })
  return await response.json()
}

export type HandoverSegment = {
  河段: string
  处置编号: string
  处置状态: string
  处置范围: string
  补件要求: string
  实际走向: string
  事实结论: string
  处置核销: string
  补件核销: string
  凭据性质: string
  可领取: boolean
  当前凭据?: string
  当前领取人?: string
}

export type HandoverClaim = {
  凭据号: string
  原包号: string
  事件编号: string
  河段: string
  处置编号: string
  领取人: string
  渠道: string
  状态: string
  领取时间: string
  调查单号: string
  调查开始: boolean
  补件接收: boolean
  补件内容: string
  补报人: string
  处置核销: boolean
  补件核销: boolean
  备注: string
}

export type HandoverPackage = {
  id: number
  包号: string
  事件ID: number
  事件编号: string
  发生河段: string
  导出人: string
  导出时间: string
  状态: string
  河段: HandoverSegment[]
  领取: HandoverClaim[]
  补件回执: Record<string, unknown>[]
}

async function handoverRequest(path: string, init?: RequestInit): Promise<Record<string, any>> {
  const response = await request(`/api/handover${path}`, init)
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) {
    const detail = payload?.detail
    throw new Error(typeof detail === 'string' ? detail : detail?.message || '交接包请求失败')
  }
  return payload
}

export async function listHandoverPackages(): Promise<HandoverPackage[]> {
  const payload = await handoverRequest('')
  return payload.items || []
}

export async function createHandoverPackage(eventId?: number, exporter = ''): Promise<HandoverPackage> {
  const payload = await handoverRequest('/packages', {
    method: 'POST',
    body: JSON.stringify({ event_id: eventId ?? null, exporter }),
  })
  return payload.package || (payload.packages || [])[0]
}

export async function getHandoverPackage(packageNo: string): Promise<HandoverPackage> {
  const payload = await handoverRequest(`/packages/${encodeURIComponent(packageNo)}`)
  return payload.package
}

export async function claimHandoverSegment(
  packageNo: string,
  body: { segment: string; claimant: string; channel: string; disposal_no?: string },
): Promise<ActionResult & { package?: HandoverPackage }> {
  return await handoverRequest(`/packages/${encodeURIComponent(packageNo)}/claims`, {
    method: 'POST',
    body: JSON.stringify(body),
  }) as ActionResult
}

export async function reopenHandoverClaim(
  packageNo: string,
  claimNo: string,
): Promise<ActionResult & { claim?: HandoverClaim }> {
  return await handoverRequest(`/packages/${encodeURIComponent(packageNo)}/reopen`, {
    method: 'POST',
    body: JSON.stringify({ claim_no: claimNo }),
  }) as ActionResult
}

export async function receiveHandoverSupplement(
  packageNo: string,
  claimNo: string,
  body: { disposal_no: string; content: string; reporter?: string },
): Promise<ActionResult & { claim?: HandoverClaim }> {
  return await handoverRequest(`/packages/${encodeURIComponent(packageNo)}/supplements`, {
    method: 'POST',
    body: JSON.stringify({ claim_no: claimNo, ...body }),
  }) as ActionResult
}

export async function verifyHandover(
  kind: 'disposed' | 'supplement',
  packageNo: string,
  claimNo: string,
  disposalNo: string,
): Promise<ActionResult & { claim?: HandoverClaim }> {
  return await handoverRequest(
    `/packages/${encodeURIComponent(packageNo)}/verify-${kind}`,
    { method: 'POST', body: JSON.stringify({ claim_no: claimNo, disposal_no: disposalNo }) },
  ) as ActionResult
}

export async function seekHandoverClaim(claimNo: string): Promise<{ package: HandoverPackage; claim: HandoverClaim }> {
  return await handoverRequest(`/claims/${encodeURIComponent(claimNo)}`) as { package: HandoverPackage; claim: HandoverClaim }
}

export async function eventHandoverReceipt(eventId: number): Promise<Record<string, any>> {
  return await handoverRequest(`/events/${eventId}/receipt`)
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  await downloadBlob(await response.blob(), `${key}.csv`)
}

export async function downloadHandoverPackage(packageNo: string): Promise<void> {
  const response = await request(`/api/handover/packages/${encodeURIComponent(packageNo)}/export`)
  if (!response.ok) throw new Error('处置交接包导出失败')
  await downloadBlob(await response.blob(), `handover-${packageNo}.csv`)
}

async function downloadBlob(blob: Blob, filename: string): Promise<void> {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}
