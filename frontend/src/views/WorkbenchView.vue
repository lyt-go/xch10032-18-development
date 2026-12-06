<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
        <button
          v-if="meta.handover"
          class="btn primary"
          data-testid="export-handover"
          type="button"
          :disabled="handoverBusy"
          @click="exportHandover"
        >
          导出待跟进河段交接包
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              v-if="meta.handover"
              class="link"
              type="button"
              :data-testid="`handover-${row.id}`"
              @click="openHandover(row)"
            >
              处置交接包
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <section v-if="meta.handover && handoverEvent" class="handover-panel" data-testid="handover-panel">
      <header class="handover-head">
        <div>
          <h3>分河段处置交接</h3>
          <p class="page-desc">
            事件 {{ handoverEvent['事件编号'] }} · {{ handoverEvent['发生河段'] }}；
            待跟进河段可导出为处置交接包，已处置河段只作历史凭据。
          </p>
        </div>
        <span class="status-legend" data-testid="handover-receipt">
          已办：{{ handoverEvent['已办河段'] || '无' }}；待办：{{ handoverEvent['待办河段'] || '无' }}
        </span>
      </header>

      <div v-if="handoverPackage" class="handover-current">
        <span>当前交接包 <strong data-testid="handover-package-no">{{ handoverPackage['包号'] }}</strong></span>
        <span>状态：{{ handoverPackage['状态'] }}</span>
        <button class="btn ghost" type="button" data-testid="handover-download" @click="downloadPackage">
          下载交接包
        </button>
      </div>

      <div v-if="handoverPackage" class="table-scroll">
        <table class="data-table compact">
          <thead>
            <tr>
              <th>河段</th><th>处置编号</th><th>处置范围</th><th>补件要求</th><th>实际走向</th>
              <th>凭据性质</th><th>可领取</th><th>处置核销</th><th>补件核销</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="segment in handoverPackage['河段']" :key="segment['河段']" :data-testid="`segment-${segment['河段']}`">
              <td><strong>{{ segment['河段'] }}</strong></td>
              <td>{{ segment['处置编号'] }}</td>
              <td>{{ segment['处置范围'] }}</td>
              <td>{{ segment['补件要求'] || '—' }}</td>
              <td>{{ segment['实际走向'] || '—' }}</td>
              <td>{{ segment['凭据性质'] }}</td>
              <td>{{ segment['可领取'] ? '可领取' : (segment['当前凭据'] || '—') }}</td>
              <td>{{ segment['处置核销'] }}</td>
              <td>{{ segment['补件核销'] }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="handover-forms">
        <form class="handover-form" data-testid="claim-form" @submit.prevent="submitClaim">
          <h4>领取当前调查交接凭据</h4>
          <label><span>河段</span>
            <select v-model="claimForm.segment" data-testid="claim-segment">
              <option v-for="segment in claimableSegments" :key="segment['河段']" :value="segment['河段']">
                {{ segment['河段'] }}
              </option>
            </select>
          </label>
          <label><span>领取人</span><input v-model="claimForm.claimant" data-testid="claim-claimant" /></label>
          <label><span>渠道</span>
            <select v-model="claimForm.channel" data-testid="claim-channel">
              <option value="线下">线下（持下载包）</option>
              <option value="线上">线上接班人</option>
            </select>
          </label>
          <button class="btn primary" type="submit" data-testid="claim-submit" :disabled="handoverBusy">
            提交领取
          </button>
        </form>

        <form class="handover-form" data-testid="reopen-form" @submit.prevent="submitReopen">
          <h4>重新打开原领取</h4>
          <label><span>原领取凭据号</span><input v-model="claimNo" data-testid="claim-no" placeholder="LQ-..." /></label>
          <button class="btn" type="submit" data-testid="reopen-submit" :disabled="handoverBusy">
            重新打开
          </button>
        </form>
      </div>

      <form v-if="handoverPackage" class="handover-form wide" data-testid="operation-form" @submit.prevent="submitSupplement">
        <h4>原领取办理（补报 / 分开核销）</h4>
        <label><span>凭据号</span><input v-model="claimNo" data-testid="operation-claim-no" /></label>
        <label><span>原处置编号</span><input v-model="operationForm.disposal_no" data-testid="operation-disposal-no" /></label>
        <label class="grow"><span>现场补报内容</span><input v-model="operationForm.content" data-testid="operation-content" /></label>
        <label><span>补报人</span><input v-model="operationForm.reporter" data-testid="operation-reporter" /></label>
        <button class="btn" type="submit" data-testid="supplement-submit" :disabled="handoverBusy">
          接收现场补报
        </button>
        <button class="btn" type="button" data-testid="verify-disposed" :disabled="handoverBusy" @click="verify('disposed')">
          核销已处置范围
        </button>
        <button class="btn" type="button" data-testid="verify-supplement" :disabled="handoverBusy" @click="verify('supplement')">
          核销补件
        </button>
      </form>

      <div v-if="handoverPackage?.领取?.length" class="table-scroll">
        <table class="data-table compact" data-testid="claim-table">
          <thead>
            <tr><th>凭据号</th><th>河段</th><th>领取人</th><th>渠道</th><th>状态</th><th>调查单号</th><th>补报</th><th>核销</th></tr>
          </thead>
          <tbody>
            <tr v-for="claim in handoverPackage['领取']" :key="claim['凭据号']">
              <td><strong>{{ claim['凭据号'] }}</strong></td>
              <td>{{ claim['河段'] }}</td>
              <td>{{ claim['领取人'] }}</td>
              <td>{{ claim['渠道'] }}</td>
              <td>{{ claim['状态'] }}</td>
              <td>{{ claim['调查单号'] || '—' }}</td>
              <td>{{ claim['补件接收'] ? claim['补报人'] : '—' }}</td>
              <td>{{ claim['处置核销'] ? '已处置核销' : '处置待核销' }} / {{ claim['补件核销'] ? '补件已核销' : '补件待核销' }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="handover-forms">
        <form class="handover-form" data-testid="seek-form" @submit.prevent="submitSeek">
          <h4>按凭据号追溯原包</h4>
          <label><span>凭据号</span><input v-model="seekNo" data-testid="seek-no" /></label>
          <button class="btn" type="submit" data-testid="seek-submit" :disabled="handoverBusy">查找真实去向</button>
        </form>
        <p v-if="seekResult" class="seek-result" data-testid="seek-result">
          原包号 {{ seekResult.package['包号'] }}，凭据 {{ seekResult.claim['凭据号'] }}，
          领取人 {{ seekResult.claim['领取人'] }}（{{ seekResult.claim['渠道'] }}），状态 {{ seekResult.claim['状态'] }}
        </p>
      </div>

      <p v-if="handoverMessage" class="handover-message" data-testid="handover-message">{{ handoverMessage }}</p>
    </section>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  claimHandoverSegment,
  createEntry,
  createHandoverPackage,
  downloadEntries,
  downloadHandoverPackage,
  eventHandoverReceipt,
  getHandoverPackage,
  listEntries,
  listHandoverPackages,
  moduleMeta,
  receiveHandoverSupplement,
  reopenHandoverClaim,
  runAction as applyAction,
  seekHandoverClaim,
  verifyHandover,
} from '@/api/backend-service'
import type { HandoverClaim, HandoverPackage, HandoverSegment } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})

// ---- 分河段处置交接包 ----
const handoverEvent = ref<EntryRow | null>(null)
const handoverPackage = ref<HandoverPackage | null>(null)
const handoverBusy = ref(false)
const handoverMessage = ref('')
const claimNo = ref('')
const seekNo = ref('')
const seekResult = ref<{ package: HandoverPackage; claim: HandoverClaim } | null>(null)
const claimForm = ref({ segment: '北段', claimant: '', channel: '线下' })
const operationForm = ref({ disposal_no: '', content: '', reporter: '' })
const claimableSegments = computed<HandoverSegment[]>(() => {
  const segments = handoverPackage.value?.['河段'] || []
  return segments.filter((segment) => segment['可领取'])
})

function handoverEventId(): number {
  return Number(handoverEvent.value?.id || 0)
}

async function refreshHandover() {
  if (!meta.handover) return
  if (!handoverEvent.value) return
  const [receiptPayload, packages] = await Promise.all([
    eventHandoverReceipt(handoverEventId()),
    listHandoverPackages(),
  ])
  handoverEvent.value = receiptPayload['事件'] as EntryRow
  const eventPackages = (packages || []).filter((pkg) => pkg['事件编号'] === handoverEvent.value?.['事件编号'])
  const latest = eventPackages[eventPackages.length - 1] || null
  handoverPackage.value = latest ? await getHandoverPackage(latest['包号']) : null
  if (latest) {
    const claimable = (latest['河段'] || []).filter((segment) => segment['可领取'])
    if (claimable.length && !claimable.map((s) => s['河段']).includes(claimForm.value.segment)) {
      claimForm.value.segment = claimable[0]['河段']
    }
    const pending = (latest['领取'] || []).find((claim) => claim['状态'] === '当前')
    if (pending) claimNo.value = claimNo.value || pending['凭据号']
  }
}

async function openHandover(row: EntryRow) {
  handoverEvent.value = row
  handoverMessage.value = ''
  seekResult.value = null
  claimNo.value = ''
  try {
    await refreshHandover()
  } catch (error) {
    handoverMessage.value = error instanceof Error ? error.message : '交接包读取失败'
  }
}

async function exportHandover() {
  handoverBusy.value = true
  handoverMessage.value = ''
  try {
    const pkg = await createHandoverPackage(handoverEventId() || undefined)
    handoverMessage.value = `已导出处置交接包 ${pkg['包号']}`
    if (!handoverEvent.value && pkg) {
      handoverEvent.value = { id: pkg['事件ID'], status: '', pending: false, abnormal: false, 事件编号: pkg['事件编号'] }
    }
    await refreshHandover()
    await reload()
  } catch (error) {
    handoverMessage.value = error instanceof Error ? error.message : '交接包导出失败'
  } finally {
    handoverBusy.value = false
  }
}

async function submitClaim() {
  if (!handoverPackage.value) return
  handoverBusy.value = true
  handoverMessage.value = ''
  try {
    const result = await claimHandoverSegment(handoverPackage.value['包号'], { ...claimForm.value })
    if (!result.ok) throw new Error(result.message)
    handoverMessage.value = result.message
    claimNo.value = (result as { claim?: HandoverClaim }).claim?.['凭据号'] || claimNo.value
    await refreshHandover()
    await reload()
  } catch (error) {
    handoverMessage.value = error instanceof Error ? error.message : '领取失败'
  } finally {
    handoverBusy.value = false
  }
}

async function submitReopen() {
  if (!handoverPackage.value || !claimNo.value) return
  handoverBusy.value = true
  handoverMessage.value = ''
  try {
    const result = await reopenHandoverClaim(handoverPackage.value['包号'], claimNo.value)
    if (!result.ok) throw new Error(result.message)
    const claim = (result as { claim?: HandoverClaim }).claim
    if (claim) operationForm.value.disposal_no = claim['处置编号']
    handoverMessage.value = result.message
    await refreshHandover()
  } catch (error) {
    handoverMessage.value = error instanceof Error ? error.message : '重新打开失败'
  } finally {
    handoverBusy.value = false
  }
}

async function submitSupplement() {
  if (!handoverPackage.value || !claimNo.value) return
  handoverBusy.value = true
  handoverMessage.value = ''
  try {
    const result = await receiveHandoverSupplement(handoverPackage.value['包号'], claimNo.value, {
      disposal_no: operationForm.value.disposal_no,
      content: operationForm.value.content,
      reporter: operationForm.value.reporter,
    })
    if (!result.ok) throw new Error(result.message)
    handoverMessage.value = result.message
    await refreshHandover()
    await reload()
  } catch (error) {
    handoverMessage.value = error instanceof Error ? error.message : '补报接收失败'
  } finally {
    handoverBusy.value = false
  }
}

async function verify(kind: 'disposed' | 'supplement') {
  if (!handoverPackage.value || !claimNo.value) return
  handoverBusy.value = true
  handoverMessage.value = ''
  try {
    const result = await verifyHandover(kind, handoverPackage.value['包号'], claimNo.value, operationForm.value.disposal_no)
    if (!result.ok) throw new Error(result.message)
    handoverMessage.value = result.message
    await refreshHandover()
    await reload()
  } catch (error) {
    handoverMessage.value = error instanceof Error ? error.message : '核销失败'
  } finally {
    handoverBusy.value = false
  }
}

async function submitSeek() {
  if (!seekNo.value) return
  handoverBusy.value = true
  handoverMessage.value = ''
  try {
    seekResult.value = await seekHandoverClaim(seekNo.value)
    handoverMessage.value = `已从原包号 ${seekResult.value.package['包号']} 找到凭据 ${seekResult.value.claim['凭据号']}`
  } catch (error) {
    seekResult.value = null
    handoverMessage.value = error instanceof Error ? error.message : '查找失败'
  } finally {
    handoverBusy.value = false
  }
}

async function downloadPackage() {
  if (!handoverPackage.value) return
  handoverMessage.value = ''
  try {
    await downloadHandoverPackage(handoverPackage.value['包号'])
  } catch (error) {
    handoverMessage.value = error instanceof Error ? error.message : '下载失败'
  }
}

const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    if (meta.key === 'basin_survey' && action === '开始调查') {
      // 开始调查必须先凭调查交接凭据从处置交接包查验领取范围。
      const claimNo = globalThis.prompt('请输入调查交接凭据号（从处置交接包领取）')?.trim()
      if (!claimNo) return
      const disposalNo = globalThis.prompt('请输入原处置编号（用于查验补件）')?.trim() || ''
      const segment = globalThis.prompt('请输入领取河段（留空则按凭据登记）')?.trim() || ''
      const result = await applyAction(meta.key, Number(row.id), action, {
        claim_no: claimNo,
        disposal_no: disposalNo,
        segment,
      })
      if (!result.ok) throw new Error(result.message)
    } else {
      const result = await applyAction(meta.key, Number(row.id), action)
      if (!result.ok) throw new Error(result.message)
    }
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
