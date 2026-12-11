<template>
  <div>
    <div class="page-title">
      <div>
        <h2>历史记录</h2>
        <div class="muted">传输、换包、命令执行记录；备份只提示，不自动删除</div>
      </div>
      <el-button :icon="Refresh" @click="loadAll">刷新</el-button>
    </div>

    <el-alert
      v-if="warnings.length"
      class="mb-12"
      type="warning"
      :closable="false"
      show-icon
      :title="`有 ${warnings.length} 个备份超过 ${warnings[0].warnDays} 天，请确认后手动清理（系统不会自动删除）`"
    >
      <el-button size="small" type="warning" plain @click="warningVisible = true">查看并清理</el-button>
    </el-alert>

    <div class="card">
      <el-tabs v-model="activeTab">
        <el-tab-pane label="传输记录" name="transfers">
          <el-table :data="transfers" stripe>
            <el-table-column prop="createdAt" label="时间" width="170">
              <template #default="{ row }">{{ formatTime(row.createdAt) }}</template>
            </el-table-column>
            <el-table-column prop="serverName" label="服务器" width="140" />
            <el-table-column prop="mappingName" label="包名" width="140" />
            <el-table-column prop="originalFilename" label="文件" min-width="180" />
            <el-table-column label="目标" min-width="240">
              <template #default="{ row }">
                <span class="mono">{{ row.finalPath || row.plannedPath }}</span>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="120">
              <template #default="{ row }">
                <el-tag size="small" :type="transferStatusType(row.status)">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="自动动作" width="130">
              <template #default="{ row }">
                <el-tag v-if="row.autoSwap" size="small" type="warning">换包</el-tag>
                <el-tag v-if="row.autoRunCommands" size="small" type="primary">命令</el-tag>
                <span v-if="!row.autoSwap && !row.autoRunCommands" class="muted">无</span>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="240" fixed="right">
              <template #default="{ row }">
                <div class="table-actions">
                  <el-button
                    v-if="row.status === 'READY'"
                    size="small"
                    type="warning"
                    @click="swap(row)"
                  >
                    换包
                  </el-button>
                  <el-button size="small" type="primary" plain @click="runCommand(row)">执行命令</el-button>
                  <el-button size="small" @click="viewTransfer(row)">详情</el-button>
                </div>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <el-tab-pane label="换包记录" name="swaps">
          <el-table :data="swaps" stripe>
            <el-table-column prop="startedAt" label="时间" width="170">
              <template #default="{ row }">{{ formatTime(row.startedAt) }}</template>
            </el-table-column>
            <el-table-column label="原文件" min-width="240">
              <template #default="{ row }"><span class="mono">{{ row.originalPath }}</span></template>
            </el-table-column>
            <el-table-column label="备份" min-width="240">
              <template #default="{ row }">
                <span class="mono">{{ row.backupPath || '首次发布，无备份' }}</span>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="130">
              <template #default="{ row }">
                <el-tag size="small" :type="row.status === 'SUCCESS' ? 'success' : row.status === 'ROLLED_BACK' ? 'warning' : 'danger'">
                  {{ row.status }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="120">
              <template #default="{ row }">
                <el-button
                  v-if="row.status === 'SUCCESS'"
                  size="small"
                  type="danger"
                  plain
                  @click="rollback(row)"
                >
                  回滚
                </el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <el-tab-pane label="命令执行" name="runs">
          <el-table :data="commandRuns" stripe>
            <el-table-column prop="startedAt" label="时间" width="170">
              <template #default="{ row }">{{ formatTime(row.startedAt) }}</template>
            </el-table-column>
            <el-table-column prop="trigger" label="触发" width="120" />
            <el-table-column label="状态" width="130">
              <template #default="{ row }">
                <el-tag size="small" :type="row.status === 'SUCCESS' ? 'success' : row.status === 'ROLLED_BACK' ? 'warning' : 'danger'">
                  {{ row.status }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="命令数" width="90">
              <template #default="{ row }">{{ row.results?.length || 0 }}</template>
            </el-table-column>
            <el-table-column label="操作" width="120">
              <template #default="{ row }">
                <el-button size="small" @click="viewRun(row)">查看输出</el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>
      </el-tabs>
    </div>

    <el-dialog v-model="detailVisible" title="传输详情" width="760px">
      <el-descriptions v-if="detail" :column="1" border size="small">
        <el-descriptions-item label="文件">{{ detail.originalFilename }}</el-descriptions-item>
        <el-descriptions-item label="服务器">{{ detail.serverName }}</el-descriptions-item>
        <el-descriptions-item label="包名">{{ detail.mappingName }}</el-descriptions-item>
        <el-descriptions-item label="计划路径"><span class="mono">{{ detail.plannedPath }}</span></el-descriptions-item>
        <el-descriptions-item label="最终路径"><span class="mono">{{ detail.finalPath || '-' }}</span></el-descriptions-item>
        <el-descriptions-item label="状态">{{ detail.status }}</el-descriptions-item>
        <el-descriptions-item v-if="detail.errorMessage" label="错误">{{ detail.errorMessage }}</el-descriptions-item>
        <el-descriptions-item v-if="detail.swap" label="换包备份">
          <span class="mono">{{ detail.swap.backupPath || '首次发布' }}</span>
        </el-descriptions-item>
      </el-descriptions>
    </el-dialog>

    <el-dialog v-model="runVisible" title="命令输出" width="820px">
      <el-descriptions v-if="selectedRun" :column="2" size="small" border class="mb-12">
        <el-descriptions-item label="状态">{{ selectedRun.status }}</el-descriptions-item>
        <el-descriptions-item label="触发">{{ selectedRun.trigger }}</el-descriptions-item>
      </el-descriptions>
      <div v-for="item in selectedRun?.results || []" :key="item.name" class="run-result">
        <div class="run-result-head">
          <el-tag size="small" :type="item.exitCode === 0 ? 'success' : 'danger'">
            {{ item.name }} / exit {{ item.exitCode }}
          </el-tag>
          <span class="muted">{{ item.durationMs }} ms</span>
        </div>
        <div class="log-view">
          <div v-if="item.stdout">{{ item.stdout }}</div>
          <div v-if="item.stderr" class="stderr">{{ item.stderr }}</div>
          <div v-if="!item.stdout && !item.stderr" class="muted">无输出</div>
        </div>
      </div>
    </el-dialog>

    <el-dialog v-model="warningVisible" title="备份清理提醒" width="820px">
      <el-alert
        type="warning"
        :closable="false"
        show-icon
        title="系统不会自动删除备份。删除后该版本将无法通过页面回滚，请确认备份已不需要。"
        class="mb-12"
      />
      <el-table :data="warnings" stripe>
        <el-table-column prop="mappingName" label="包名" width="140" />
        <el-table-column label="备份文件" min-width="320">
          <template #default="{ row }"><span class="mono">{{ row.backupPath }}</span></template>
        </el-table-column>
        <el-table-column label="已保留" width="100">
          <template #default="{ row }">{{ row.ageDays }} 天</template>
        </el-table-column>
        <el-table-column label="操作" width="120">
          <template #default="{ row }">
            <el-button size="small" type="danger" plain @click="deleteBackup(row)">删除备份</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-dialog>

    <CommandRunDialog
      v-model:visible="commandDialogVisible"
      :server-id="commandDialogProps.serverId"
      :mapping-id="commandDialogProps.mappingId"
      :transfer-id="commandDialogProps.transferId"
    />
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Refresh } from '@element-plus/icons-vue'
import { api, apiError } from '../api/client'
import CommandRunDialog from '../components/CommandRunDialog.vue'

const activeTab = ref('transfers')
const transfers = ref<any[]>([])
const swaps = ref<any[]>([])
const commandRuns = ref<any[]>([])
const detailVisible = ref(false)
const detail = ref<any>(null)
const runVisible = ref(false)
const selectedRun = ref<any>(null)
const commandDialogVisible = ref(false)
const commandDialogProps = ref({ serverId: '', mappingId: '', transferId: '' })
const warnings = ref<any[]>([])
const warningVisible = ref(false)

function formatTime(value: string) {
  if (!value) return '-'
  return new Date(value).toLocaleString()
}

function transferStatusType(status: string) {
  if (['READY', 'SWAPPED', 'SUCCESS'].includes(status)) return 'success'
  if (['FAILED', 'CANCELED'].includes(status)) return 'danger'
  if (['PARTIAL', 'ROLLED_BACK'].includes(status)) return 'warning'
  return 'info'
}

async function loadAll() {
  try {
    const [transferRes, swapRes, runRes, warningRes] = await Promise.all([
      api.get('/transfers'),
      api.get('/swaps'),
      api.get('/command-runs'),
      api.get('/swaps/backup-warnings'),
    ])
    transfers.value = transferRes.data
    swaps.value = swapRes.data
    commandRuns.value = runRes.data
    warnings.value = warningRes.data
  } catch (error) {
    ElMessage.error(apiError(error))
  }
}

async function swap(row: any) {
  try {
    await ElMessageBox.confirm(
      `将备份旧包并把 ${row.finalPath || row.plannedPath} 替换为原包名，确定继续？`,
      '确认换包',
      { type: 'warning', confirmButtonText: '确认', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await api.post(`/transfers/${row.id}/swap`)
    ElMessage.success('换包成功')
    await loadAll()
  } catch (error) {
    ElMessage.error(apiError(error))
  }
}

function runCommand(row: any) {
  commandDialogProps.value = {
    serverId: row.serverId,
    mappingId: row.mappingId,
    transferId: row.id,
  }
  commandDialogVisible.value = true
}

async function viewTransfer(row: any) {
  try {
    const { data } = await api.get(`/transfers/${row.id}`)
    detail.value = data
    detailVisible.value = true
  } catch (error) {
    ElMessage.error(apiError(error))
  }
}

function viewRun(row: any) {
  selectedRun.value = row
  runVisible.value = true
}

async function rollback(row: any) {
  try {
    await ElMessageBox.confirm(
      '将把当前包移到 rejected 文件，并恢复备份。确定回滚？',
      '确认回滚',
      { type: 'warning', confirmButtonText: '回滚', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await api.post(`/swaps/${row.id}/rollback`)
    ElMessage.success('已回滚')
    await loadAll()
  } catch (error) {
    ElMessage.error(apiError(error))
  }
}

async function deleteBackup(row: any) {
  try {
    await ElMessageBox.confirm(
      `确定删除备份文件？\n${row.backupPath}\n\n删除后无法通过页面回滚该版本。`,
      '删除备份',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await api.post(`/swaps/${row.id}/delete-backup`)
    ElMessage.success('备份已删除')
    await loadAll()
  } catch (error) {
    ElMessage.error(apiError(error))
  }
}

onMounted(loadAll)
</script>

<style scoped>
.mb-12 {
  margin-bottom: 12px;
}
.run-result {
  margin-bottom: 14px;
}
.run-result-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 6px;
}
</style>
