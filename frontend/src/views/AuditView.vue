<template>
  <div>
    <div class="page-title">
      <div>
        <h2>审计日志</h2>
        <div class="muted">登录、配置变更、传输、换包、命令执行、回滚记录</div>
      </div>
      <el-button :icon="Refresh" @click="loadLogs">刷新</el-button>
    </div>
    <div class="card">
      <el-table :data="logs" stripe>
        <el-table-column label="时间" width="180">
          <template #default="{ row }">{{ formatTime(row.createdAt) }}</template>
        </el-table-column>
        <el-table-column prop="actor" label="操作人" width="120" />
        <el-table-column prop="action" label="动作" width="150" />
        <el-table-column prop="resourceType" label="资源" width="120" />
        <el-table-column prop="resourceId" label="资源 ID" width="220">
          <template #default="{ row }"><span class="mono">{{ row.resourceId }}</span></template>
        </el-table-column>
        <el-table-column prop="clientIp" label="IP" width="140" />
        <el-table-column label="详情" min-width="260">
          <template #default="{ row }"><span class="mono">{{ row.detailJson }}</span></template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Refresh } from '@element-plus/icons-vue'
import { api, apiError } from '../api/client'

const logs = ref<any[]>([])

function formatTime(value: string) {
  return value ? new Date(value).toLocaleString() : '-'
}

async function loadLogs() {
  try {
    const { data } = await api.get('/audit-logs')
    logs.value = data
  } catch (error) {
    ElMessage.error(apiError(error))
  }
}

onMounted(loadLogs)
</script>
