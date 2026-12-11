<template>
  <div>
    <div class="page-title">
      <div>
        <h2>传输工作台</h2>
        <div class="muted">拖入构建包，识别包映射，传输到服务器并可选自动换包/执行命令</div>
      </div>
      <el-button :icon="Refresh" @click="loadServers">刷新服务器</el-button>
    </div>

    <el-row :gutter="16">
      <el-col :span="15">
        <div class="card">
          <el-form label-position="top">
            <el-form-item label="目标服务器">
              <el-select
                v-model="selectedServerId"
                placeholder="选择服务器"
                style="width: 100%"
                @change="onServerChange"
              >
                <el-option
                  v-for="server in servers"
                  :key="server.id"
                  :label="`${server.name}（${server.host}:${server.port}）`"
                  :value="server.id"
                />
              </el-select>
            </el-form-item>
          </el-form>

          <div
            class="dropzone"
            :class="{ active: dragActive }"
            @click="fileInput?.click()"
            @dragover.prevent="dragActive = true"
            @dragleave.prevent="dragActive = false"
            @drop.prevent="onDrop"
          >
            <el-icon :size="42"><UploadFilled /></el-icon>
            <div class="drop-title">
              {{ file ? file.name : '把包拖到这里，或点击选择文件' }}
            </div>
            <div class="muted">
              {{ file ? formatSize(file.size) : '不限制大小和扩展名；上传后由后端转发到服务器' }}
            </div>
            <input ref="fileInput" type="file" class="hidden-input" @change="onFileInput" />
          </div>

          <el-alert
            v-if="matchError"
            class="mt-12"
            type="error"
            :closable="false"
            :title="matchError"
            show-icon
          />

          <template v-if="candidates.length">
            <el-divider content-position="left">匹配结果</el-divider>
            <el-form label-position="top">
              <el-form-item v-if="candidates.length > 1" label="匹配到多个包，请选择">
                <el-select v-model="selectedMappingId" style="width: 100%">
                  <el-option
                    v-for="item in candidates"
                    :key="item.mappingId"
                    :label="`${item.displayName || item.packageName}（${item.matchType}）`"
                    :value="item.mappingId"
                  />
                </el-select>
              </el-form-item>
            </el-form>

            <el-descriptions v-if="selectedCandidate" :column="1" border size="small">
              <el-descriptions-item label="包名">
                {{ selectedCandidate.packageName }}
                <span v-if="selectedCandidate.displayName" class="muted">
                  / {{ selectedCandidate.displayName }}
                </span>
              </el-descriptions-item>
              <el-descriptions-item label="远程目录">
                <span class="mono">{{ selectedCandidate.target.remoteDir }}</span>
              </el-descriptions-item>
              <el-descriptions-item label="上传后路径">
                <span class="mono">{{ selectedCandidate.target.plannedPath }}</span>
              </el-descriptions-item>
              <el-descriptions-item label="重名规则">
                自动加序号，例如 <span class="mono">xxx.1{{ selectedCandidate.target.suffix }}</span>
              </el-descriptions-item>
              <el-descriptions-item label="命令">
                <div v-if="selectedCandidate.commands.length" class="command-list">
                  <div v-for="command in selectedCandidate.commands" :key="command.id" class="command-item">
                    <el-tag size="small" type="info">{{ command.name }}</el-tag>
                    <span class="mono">{{ command.command }}</span>
                  </div>
                </div>
                <span v-else class="muted">未配置命令</span>
              </el-descriptions-item>
            </el-descriptions>

            <el-divider content-position="left">上传后动作</el-divider>
            <div class="options">
              <el-checkbox v-model="autoSwap">上传后自动换包</el-checkbox>
              <el-checkbox v-model="autoRun">上传后自动执行命令</el-checkbox>
            </div>
            <el-alert
              v-if="autoRun && !autoSwap"
              type="warning"
              :closable="false"
              show-icon
              title="未开启自动换包：命令将作用于当前线上文件，新包仍是后缀文件。"
              class="mt-12"
            />

            <div class="actions">
              <el-button
                type="primary"
                size="large"
                :loading="busy"
                :disabled="!file || !selectedCandidate"
                @click="startTransfer"
              >
                开始传输
              </el-button>
              <el-button size="large" @click="resetAll">清空</el-button>
            </div>
          </template>
        </div>
      </el-col>

      <el-col :span="9">
        <div class="card">
          <div class="side-title">
            <span>传输状态</span>
            <el-tag :type="statusType" effect="plain">{{ statusLabel }}</el-tag>
          </div>
          <el-progress
            :percentage="uploadPercent"
            :stroke-width="10"
            :status="uploadPercent >= 100 ? 'success' : undefined"
          />
          <div class="progress-caption">浏览器 → 应用</div>
          <el-progress
            class="mt-12"
            :percentage="transferPercent"
            :stroke-width="10"
            :status="transferPercent >= 100 ? 'success' : undefined"
          />
          <div class="progress-caption">应用 → 目标服务器</div>

          <el-divider />
          <el-descriptions :column="1" size="small">
            <el-descriptions-item label="阶段">{{ phaseLabel }}</el-descriptions-item>
            <el-descriptions-item v-if="progress.total" label="大小">
              {{ formatSize(progress.bytes || 0) }} / {{ formatSize(progress.total || 0) }}
            </el-descriptions-item>
            <el-descriptions-item v-if="progress.speedBps" label="速度">
              {{ formatSize(progress.speedBps) }}/s
            </el-descriptions-item>
            <el-descriptions-item v-if="progress.etaSec" label="剩余">
              约 {{ progress.etaSec }} 秒
            </el-descriptions-item>
          </el-descriptions>

          <el-alert
            v-if="errorMessage"
            class="mt-12"
            type="error"
            :closable="false"
            show-icon
            :title="errorMessage"
          />

          <template v-if="finalPath">
            <el-divider content-position="left">完成</el-divider>
            <el-alert type="success" :closable="false" show-icon title="传输完成">
              <div class="mono">{{ finalPath }}</div>
            </el-alert>
            <div class="actions mt-12">
              <el-button
                type="warning"
                :disabled="transfer?.status !== 'READY'"
                @click="swapNow"
              >
                换包
              </el-button>
              <el-button
                type="primary"
                plain
                :disabled="!selectedCandidate?.commands?.length"
                @click="openCommandDialog"
              >
                执行命令
              </el-button>
            </div>
          </template>

          <template v-if="swapResult">
            <el-divider content-position="left">换包结果</el-divider>
            <el-descriptions :column="1" size="small">
              <el-descriptions-item label="状态">
                <el-tag :type="swapResult.status === 'SUCCESS' ? 'success' : 'danger'">
                  {{ swapResult.status }}
                </el-tag>
              </el-descriptions-item>
              <el-descriptions-item label="备份">
                <span class="mono">{{ swapResult.backupPath || '首次发布，无备份' }}</span>
              </el-descriptions-item>
              <el-descriptions-item label="替换为">
                <span class="mono">{{ swapResult.originalPath }}</span>
              </el-descriptions-item>
            </el-descriptions>
          </template>

          <template v-if="commandRun">
            <el-divider content-position="left">命令执行</el-divider>
            <el-tag :type="commandRun.status === 'SUCCESS' ? 'success' : 'danger'">
              {{ commandRun.status }}
            </el-tag>
            <div v-if="commandRun.results?.length" class="mt-12">
              <div v-for="item in commandRun.results" :key="item.name" class="command-result">
                <el-tag size="small" :type="item.exitCode === 0 ? 'success' : 'danger'">
                  {{ item.name }} / exit {{ item.exitCode }}
                </el-tag>
                <span class="muted">{{ item.durationMs }} ms</span>
              </div>
            </div>
          </template>

          <template v-if="logs.length">
            <el-divider content-position="left">执行日志</el-divider>
            <div class="log-view">
              <div
                v-for="(line, index) in logs"
                :key="index"
                :class="{ stderr: line.stream === 'stderr' }"
              >{{ line.text }}</div>
            </div>
          </template>
        </div>
      </el-col>
    </el-row>

    <CommandRunDialog
      v-model:visible="commandDialogVisible"
      :server-id="commandDialogProps.serverId"
      :mapping-id="commandDialogProps.mappingId"
      :transfer-id="commandDialogProps.transferId"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Refresh, UploadFilled } from '@element-plus/icons-vue'
import { api, apiError, sse } from '../api/client'
import CommandRunDialog from '../components/CommandRunDialog.vue'

const servers = ref<any[]>([])
const selectedServerId = ref('')
const file = ref<File | null>(null)
const fileInput = ref<HTMLInputElement>()
const dragActive = ref(false)
const candidates = ref<any[]>([])
const selectedMappingId = ref('')
const autoSwap = ref(false)
const autoRun = ref(false)
const busy = ref(false)
const matchError = ref('')
const errorMessage = ref('')
const transferId = ref('')
const transfer = ref<any>(null)
const uploadPercent = ref(0)
const transferPercent = ref(0)
const progress = ref<any>({})
const phase = ref('idle')
const status = ref('')
const finalPath = ref('')
const swapResult = ref<any>(null)
const commandRun = ref<any>(null)
const logs = ref<{ text: string; stream?: string }[]>([])
const eventSource = ref<EventSource | null>(null)
const commandDialogVisible = ref(false)
const commandDialogProps = ref({ serverId: '', mappingId: '', transferId: '' })

const selectedCandidate = computed(
  () => candidates.value.find((item) => item.mappingId === selectedMappingId.value) || candidates.value[0],
)

const statusLabel = computed(() => {
  if (errorMessage.value) return '失败'
  if (status.value) return status.value
  if (busy.value) return '进行中'
  return '空闲'
})
const statusType = computed(() => {
  if (errorMessage.value || status.value === 'FAILED') return 'danger'
  if (status.value === 'PARTIAL' || status.value === 'ROLLED_BACK') return 'warning'
  if (status.value === 'READY' || status.value === 'SUCCESS' || status.value === 'SWAPPED') return 'success'
  return 'info'
})
const phaseLabel = computed(() => {
  const map: Record<string, string> = {
    idle: '等待操作',
    receiving: '上传到应用',
    queued: '排队中',
    connecting: '连接目标服务器',
    uploading: '传输到目标服务器',
    verifying: '校验文件',
    finalizing: '生成最终文件名',
    done: '上传完成',
    swapping: '换包中',
    running_commands: '执行命令中',
    finished: '完成',
  }
  return map[phase.value] || phase.value || '等待操作'
})

function formatSize(bytes: number) {
  if (!bytes && bytes !== 0) return '-'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let value = bytes
  let index = 0
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024
    index++
  }
  return `${value.toFixed(index === 0 ? 0 : 1)} ${units[index]}`
}

async function loadServers() {
  try {
    const { data } = await api.get('/servers')
    servers.value = data
    if (!selectedServerId.value && data.length) {
      selectedServerId.value = data[0].id
    }
  } catch (error) {
    ElMessage.error(apiError(error))
  }
}

async function onServerChange() {
  resetTransferState()
  if (file.value) {
    await doMatch()
  }
}

function onFileInput(event: Event) {
  const input = event.target as HTMLInputElement
  if (input.files?.length) {
    pickFile(input.files[0])
    input.value = ''
  }
}

function onDrop(event: DragEvent) {
  dragActive.value = false
  if (event.dataTransfer?.files?.length) {
    pickFile(event.dataTransfer.files[0])
  }
}

async function pickFile(nextFile: File) {
  file.value = nextFile
  resetTransferState()
  await doMatch()
}

async function doMatch() {
  matchError.value = ''
  candidates.value = []
  selectedMappingId.value = ''
  if (!selectedServerId.value) {
    matchError.value = '请先选择目标服务器'
    return
  }
  if (!file.value) return
  try {
    const { data } = await api.post('/match', {
      serverId: selectedServerId.value,
      filename: file.value.name,
    })
    candidates.value = data.candidates || []
    if (!candidates.value.length) {
      matchError.value = '未匹配到包映射。请先在“包映射”中配置包名/匹配规则。'
    } else {
      selectedMappingId.value = candidates.value[0].mappingId
    }
  } catch (error) {
    matchError.value = apiError(error)
  }
}

function resetTransferState() {
  closeEvents()
  transferId.value = ''
  transfer.value = null
  uploadPercent.value = 0
  transferPercent.value = 0
  progress.value = {}
  phase.value = 'idle'
  status.value = ''
  finalPath.value = ''
  errorMessage.value = ''
  swapResult.value = null
  commandRun.value = null
  logs.value = []
}

function resetAll() {
  resetTransferState()
  file.value = null
  candidates.value = []
  selectedMappingId.value = ''
  matchError.value = ''
}

function pushLog(text: string, stream?: string) {
  logs.value.push({ text, stream })
  if (logs.value.length > 800) logs.value.splice(0, logs.value.length - 800)
}

function openEvents(id: string) {
  closeEvents()
  const source = sse(`/transfers/${id}/events`)
  eventSource.value = source
  source.addEventListener('progress', (event: MessageEvent) => {
    const data = JSON.parse(event.data)
    progress.value = data
    if (data.phase === 'receiving') {
      uploadPercent.value = data.percent ?? 0
    }
    if (data.phase === 'uploading') {
      phase.value = 'uploading'
      transferPercent.value = data.percent ?? 0
    }
  })
  source.addEventListener('status', (event: MessageEvent) => {
    const data = JSON.parse(event.data)
    status.value = data.status
    phase.value = data.status.toLowerCase()
    if (data.status === 'QUEUED') transferPercent.value = 5
    if (data.status === 'CONNECTING') transferPercent.value = 10
    if (data.status === 'SWAPPING' || data.status === 'SWAPPED') {
      phase.value = 'swapping'
    }
    if (data.status === 'RUNNING_COMMANDS') {
      phase.value = 'running_commands'
    }
  })
  source.addEventListener('done', (event: MessageEvent) => {
    const data = JSON.parse(event.data)
    finalPath.value = data.finalPath
    transferPercent.value = 100
    uploadPercent.value = 100
    status.value = 'READY'
    phase.value = 'done'
  })
  source.addEventListener('command', (event: MessageEvent) => {
    const data = JSON.parse(event.data)
    pushLog(data.chunk, data.stream)
  })
  source.addEventListener('error', (event: MessageEvent) => {
    if (!event.data) return
    try {
      const data = JSON.parse(event.data)
      errorMessage.value = data.message || data.code || '传输失败'
    } catch {
      errorMessage.value = '传输失败'
    }
  })
  source.addEventListener('finished', async (event: MessageEvent) => {
    const data = JSON.parse(event.data)
    status.value = data.status
    phase.value = 'finished'
    if (data.swap) swapResult.value = data.swap
    if (data.commandRun) commandRun.value = data.commandRun
    if (data.status === 'FAILED') {
      errorMessage.value = errorMessage.value || '传输或换包失败'
    }
    if (data.status === 'ROLLED_BACK') {
      ElMessage.warning('命令执行失败，已自动回滚到上一版本')
    }
    closeEvents()
    busy.value = false
    if (id) await loadTransfer(id)
  })
  source.onerror = () => {
    // EventSource will reconnect automatically; avoid false alarm after close.
    if (eventSource.value === source && busy.value) {
      pushLog('事件流连接中断，正在重连…')
    }
  }
}

async function startTransfer() {
  if (!file.value || !selectedCandidate.value) return
  busy.value = true
  resetTransferState()
  busy.value = true
  phase.value = 'receiving'
  status.value = 'CREATED'
  try {
    const { data } = await api.post('/transfers', {
      serverId: selectedServerId.value,
      mappingId: selectedCandidate.value.mappingId,
      filename: file.value.name,
      sizeBytes: file.value.size,
      autoSwap: autoSwap.value,
      autoRunCommands: autoRun.value,
    })
    transferId.value = data.id
    transfer.value = data
    openEvents(data.id)
    await api.put(`/transfers/${data.id}/content`, file.value, {
      headers: { 'Content-Type': 'application/octet-stream' },
      onUploadProgress: (event) => {
        if (event.total) {
          uploadPercent.value = Math.round((event.loaded / event.total) * 100)
        }
      },
    })
    uploadPercent.value = 100
  } catch (error) {
    errorMessage.value = apiError(error)
    status.value = 'FAILED'
    busy.value = false
    closeEvents()
  }
}

async function loadTransfer(id: string) {
  try {
    const { data } = await api.get(`/transfers/${id}`)
    transfer.value = data
    finalPath.value = data.finalPath || finalPath.value
    status.value = data.status
    if (data.swap) swapResult.value = data.swap
    if (data.commandRun) commandRun.value = data.commandRun
  } catch {
    // ignore
  }
}

async function swapNow() {
  if (!transferId.value) return
  try {
    await ElMessageBox.confirm(
      '将备份线上旧包，并把刚上传的新包改名为原包名。确定继续？',
      '确认换包',
      { type: 'warning', confirmButtonText: '确认换包', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  busy.value = true
  try {
    const { data } = await api.post(`/transfers/${transferId.value}/swap`)
    swapResult.value = data
    status.value = 'SWAPPED'
    ElMessage.success('换包成功')
    await loadTransfer(transferId.value)
  } catch (error) {
    ElMessage.error(apiError(error))
  } finally {
    busy.value = false
  }
}

function openCommandDialog() {
  if (!selectedCandidate.value) return
  commandDialogProps.value = {
    serverId: selectedServerId.value,
    mappingId: selectedCandidate.value.mappingId,
    transferId: transferId.value,
  }
  commandDialogVisible.value = true
}

function closeEvents() {
  if (eventSource.value) {
    eventSource.value.close()
    eventSource.value = null
  }
}

onMounted(loadServers)
onBeforeUnmount(closeEvents)
</script>

<style scoped>
.dropzone {
  border: 2px dashed #cbd5e1;
  border-radius: 12px;
  padding: 36px 20px;
  text-align: center;
  cursor: pointer;
  transition: 0.15s ease;
  color: #64748b;
  background: #f8fafc;
}
.dropzone:hover,
.dropzone.active {
  border-color: #2563eb;
  background: #eff6ff;
  color: #1d4ed8;
}
.drop-title {
  margin-top: 8px;
  font-size: 16px;
  font-weight: 600;
  color: #334155;
  word-break: break-all;
}
.hidden-input {
  display: none;
}
.mt-12 {
  margin-top: 12px;
}
.options {
  display: flex;
  gap: 20px;
  flex-wrap: wrap;
}
.actions {
  display: flex;
  gap: 10px;
  margin-top: 18px;
  flex-wrap: wrap;
}
.command-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.command-item {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.command-result {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 6px;
}
.side-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-weight: 650;
  margin-bottom: 16px;
}
.progress-caption {
  color: #94a3b8;
  font-size: 12px;
  margin-top: 4px;
}
</style>
