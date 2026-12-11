<template>
  <el-dialog
    :model-value="visible"
    title="执行命令"
    width="760px"
    destroy-on-close
    @update:model-value="(value) => emit('update:visible', value)"
    @closed="closeEvents"
  >
    <div class="run-head">
      <el-tag :type="statusType" effect="plain">{{ status || '准备中' }}</el-tag>
      <el-button size="small" :loading="loading" @click="start">重新执行</el-button>
    </div>
    <el-alert
      v-if="errorMessage"
      type="error"
      :closable="false"
      show-icon
      :title="errorMessage"
      class="mb-12"
    />
    <div v-if="currentCommand" class="current">
      当前命令：<span class="mono">{{ currentCommand }}</span>
    </div>
    <div ref="logRef" class="log-view">
      <div v-for="(line, index) in logs" :key="index" :class="{ stderr: line.stream === 'stderr' }">
        {{ line.text }}
      </div>
      <div v-if="!logs.length" class="muted">暂无输出</div>
    </div>
    <div v-if="results.length" class="results">
      <el-divider content-position="left">执行结果</el-divider>
      <div v-for="item in results" :key="item.name" class="result-row">
        <el-tag size="small" :type="item.exitCode === 0 ? 'success' : 'danger'">
          {{ item.name }} / exit {{ item.exitCode }}
        </el-tag>
        <span class="muted">{{ item.durationMs }} ms</span>
        <span v-if="item.timedOut" class="danger-text">超时</span>
        <span v-if="item.truncated" class="danger-text">输出已截断</span>
      </div>
    </div>
    <template #footer>
      <el-button @click="emit('update:visible', false)">关闭</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api, apiError, sse } from '../api/client'

const props = defineProps<{
  visible: boolean
  serverId: string
  mappingId: string
  transferId?: string
  swapId?: string
}>()
const emit = defineEmits<{ (event: 'update:visible', value: boolean): void }>()

const loading = ref(false)
const status = ref('')
const errorMessage = ref('')
const currentCommand = ref('')
const logs = ref<{ text: string; stream?: string }[]>([])
const results = ref<any[]>([])
const eventSource = ref<EventSource | null>(null)
const logRef = ref<HTMLElement>()

const statusType = computed(() => {
  if (errorMessage.value || status.value === 'FAILED') return 'danger'
  if (status.value === 'SUCCESS') return 'success'
  if (status.value === 'ROLLED_BACK') return 'warning'
  return 'info'
})

watch(
  () => props.visible,
  (visible) => {
    if (visible) {
      start()
    } else {
      closeEvents()
    }
  },
)

function pushLog(text: string, stream?: string) {
  logs.value.push({ text, stream })
  if (logs.value.length > 2000) logs.value.splice(0, logs.value.length - 2000)
  nextTick(() => {
    if (logRef.value) logRef.value.scrollTop = logRef.value.scrollHeight
  })
}

function closeEvents() {
  if (eventSource.value) {
    eventSource.value.close()
    eventSource.value = null
  }
}

async function start() {
  if (!props.serverId || !props.mappingId) {
    ElMessage.warning('缺少服务器或包映射')
    return
  }
  closeEvents()
  loading.value = true
  status.value = 'RUNNING'
  errorMessage.value = ''
  currentCommand.value = ''
  logs.value = []
  results.value = []
  try {
    const { data } = await api.post('/command-runs', {
      serverId: props.serverId,
      mappingId: props.mappingId,
      transferId: props.transferId || null,
      swapId: props.swapId || null,
      trigger: 'manual',
    })
    const source = sse(`/command-runs/${data.id}/events`)
    eventSource.value = source
    source.addEventListener('status', (event: MessageEvent) => {
      if (!event.data) return
      const payload = JSON.parse(event.data)
      status.value = payload.status
      if (payload.name) currentCommand.value = payload.name
    })
    source.addEventListener('command', (event: MessageEvent) => {
      if (!event.data) return
      const payload = JSON.parse(event.data)
      pushLog(payload.chunk, payload.stream)
    })
    source.addEventListener('done', (event: MessageEvent) => {
      if (!event.data) return
      const payload = JSON.parse(event.data)
      status.value = payload.status
      results.value = payload.results || []
      if (payload.errorMessage) errorMessage.value = payload.errorMessage
      closeEvents()
      loading.value = false
    })
    source.addEventListener('error', (event: MessageEvent) => {
      if (!event.data) return
      const payload = JSON.parse(event.data)
      errorMessage.value = payload.message || payload.code || '执行失败'
      loading.value = false
    })
    source.onerror = () => {
      // keep EventSource reconnect behavior; only surface if we have no data yet
    }
  } catch (error) {
    errorMessage.value = apiError(error)
    loading.value = false
  }
}

onBeforeUnmount(closeEvents)
</script>

<style scoped>
.run-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}
.mb-12 {
  margin-bottom: 12px;
}
.current {
  font-size: 13px;
  color: #475569;
  margin-bottom: 8px;
}
.results {
  margin-top: 12px;
}
.result-row {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 6px;
}
</style>
