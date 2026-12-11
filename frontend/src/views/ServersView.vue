<template>
  <div>
    <div class="page-title">
      <div>
        <h2>服务器管理</h2>
        <div class="muted">配置 SSH/SFTP 目标机；密码和私钥都会加密保存</div>
      </div>
      <el-button type="primary" @click="openCreate">新增服务器</el-button>
    </div>

    <div class="card">
      <el-table :data="servers" stripe>
        <el-table-column prop="name" label="名称" min-width="140" />
        <el-table-column label="地址" min-width="180">
          <template #default="{ row }">
            <span class="mono">{{ row.host }}:{{ row.port }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="username" label="用户" width="120" />
        <el-table-column label="认证" width="100">
          <template #default="{ row }">
            <el-tag size="small" effect="plain">
              {{ row.authType === 'key' ? '密钥' : '密码' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="指纹策略" width="120">
          <template #default="{ row }">
            <el-tag size="small" :type="row.hostKeyPolicy === 'insecure' ? 'danger' : 'info'">
              {{ row.hostKeyPolicy }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="最近测试" min-width="180">
          <template #default="{ row }">
            <el-tag v-if="row.lastTestOk === true" size="small" type="success">成功</el-tag>
            <el-tag v-else-if="row.lastTestOk === false" size="small" type="danger">失败</el-tag>
            <span v-else class="muted">未测试</span>
            <div v-if="row.lastTestMessage" class="muted">{{ row.lastTestMessage }}</div>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="240" fixed="right">
          <template #default="{ row }">
            <div class="table-actions">
              <el-button size="small" @click="testServer(row, false)">测试</el-button>
              <el-button size="small" @click="openEdit(row)">编辑</el-button>
              <el-button size="small" type="danger" plain @click="removeServer(row)">删除</el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog
      v-model="dialogVisible"
      :title="editingId ? '编辑服务器' : '新增服务器'"
      width="680px"
      destroy-on-close
    >
      <el-form :model="form" label-position="top">
        <el-row :gutter="14">
          <el-col :span="12">
            <el-form-item label="名称" required>
              <el-input v-model="form.name" placeholder="prod-app-01" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="主机/IP" required>
              <el-input v-model="form.host" placeholder="10.0.0.11" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="端口">
              <el-input-number v-model="form.port" :min="1" :max="65535" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="16">
            <el-form-item label="用户名" required>
              <el-input v-model="form.username" placeholder="deploy" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item label="认证方式">
          <el-radio-group v-model="form.authType">
            <el-radio-button value="password">密码</el-radio-button>
            <el-radio-button value="key">私钥</el-radio-button>
          </el-radio-group>
        </el-form-item>

        <template v-if="form.authType === 'password'">
          <el-form-item label="密码">
            <el-input
              v-model="form.password"
              type="password"
              show-password
              :placeholder="editingId ? '留空表示不修改' : '请输入密码'"
            />
          </el-form-item>
        </template>
        <template v-else>
          <el-form-item label="私钥内容">
            <el-input
              v-model="form.privateKey"
              type="textarea"
              :rows="6"
              :placeholder="editingId ? '留空表示不修改' : '-----BEGIN OPENSSH PRIVATE KEY-----'"
            />
          </el-form-item>
          <el-form-item label="私钥口令（可选）">
            <el-input v-model="form.passphrase" type="password" show-password placeholder="留空表示无口令" />
          </el-form-item>
        </template>

        <el-row :gutter="14">
          <el-col :span="12">
            <el-form-item label="主机指纹策略">
              <el-select v-model="form.hostKeyPolicy" style="width: 100%">
                <el-option label="pin（推荐：首次确认后固定）" value="pin" />
                <el-option label="known_hosts（使用已有基线）" value="known_hosts" />
                <el-option label="insecure（不校验，仅实验）" value="insecure" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="Shell">
              <el-input v-model="form.shell" placeholder="/bin/bash -lc" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item v-if="form.hostKeyPolicy === 'pin'" label="已信任的主机指纹">
          <el-input v-model="form.hostKeyFingerprint" placeholder="首次测试连接后确认并保存" />
        </el-form-item>
        <el-form-item v-if="form.hostKeyPolicy === 'known_hosts'" label="known_hosts 内容">
          <el-input
            v-model="form.knownHosts"
            type="textarea"
            :rows="4"
            placeholder="粘贴 known_hosts 文件内容"
          />
        </el-form-item>

        <el-form-item label="启用">
          <el-switch v-model="form.enabled" />
        </el-form-item>
      </el-form>

      <el-alert
        v-if="testMessage"
        class="mb-12"
        :type="testOk ? 'success' : 'error'"
        :closable="false"
        show-icon
        :title="testMessage"
      >
        <div v-if="testResult?.fingerprint" class="mono">指纹：{{ testResult.fingerprint }}</div>
        <div v-for="dir in testResult?.dirs || []" :key="dir.path" class="mono">
          {{ dir.path }} / {{ dir.exists ? '存在' : '不存在' }} / {{ dir.writable ? '可写' : '不可写' }}
          <span v-if="dir.message" class="muted">（{{ dir.message }}）</span>
        </div>
        <div v-if="testResult?.dockerCompose" class="mono">
          {{ testResult.dockerCompose }}
        </div>
      </el-alert>

      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button v-if="editingId" :loading="testing" @click="testServer(form, false)">测试连接</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api, apiError, apiErrorCode, apiErrorPayload } from '../api/client'

const servers = ref<any[]>([])
const dialogVisible = ref(false)
const editingId = ref('')
const saving = ref(false)
const testing = ref(false)
const testMessage = ref('')
const testOk = ref(false)
const testResult = ref<any>(null)

const emptyForm = () => ({
  name: '',
  host: '',
  port: 22,
  username: '',
  authType: 'password',
  password: '',
  privateKey: '',
  passphrase: '',
  hostKeyPolicy: 'pin',
  hostKeyFingerprint: '',
  knownHosts: '',
  shell: '/bin/bash -lc',
  enabled: true,
})
const form = reactive<any>(emptyForm())

async function loadServers() {
  try {
    const { data } = await api.get('/servers')
    servers.value = data
  } catch (error) {
    ElMessage.error(apiError(error))
  }
}

function resetTest() {
  testMessage.value = ''
  testResult.value = null
  testOk.value = false
}

function openCreate() {
  Object.assign(form, emptyForm())
  editingId.value = ''
  resetTest()
  dialogVisible.value = true
}

function openEdit(row: any) {
  Object.assign(form, {
    ...emptyForm(),
    ...row,
    password: '',
    privateKey: '',
    passphrase: '',
  })
  editingId.value = row.id
  resetTest()
  dialogVisible.value = true
}

async function save() {
  if (!form.name || !form.host || !form.username) {
    ElMessage.warning('请填写名称、主机和用户名')
    return
  }
  saving.value = true
  try {
    const payload = { ...form }
    if (editingId.value) {
      await api.put(`/servers/${editingId.value}`, payload)
      ElMessage.success('已保存')
    } else {
      const { data } = await api.post('/servers', payload)
      editingId.value = data.id
      ElMessage.success('已创建，可以测试连接')
    }
    await loadServers()
    dialogVisible.value = false
  } catch (error) {
    ElMessage.error(apiError(error))
  } finally {
    saving.value = false
  }
}

async function testServer(row: any, trustHostKey: boolean) {
  const serverId = row.id || editingId.value
  if (!serverId) {
    ElMessage.warning('请先保存服务器，再测试连接')
    return
  }
  testing.value = true
  resetTest()
  try {
    const { data } = await api.post(`/servers/${serverId}/test`, { trustHostKey })
    testOk.value = true
    testResult.value = data
    testMessage.value = '连接成功'
    ElMessage.success('连接成功')
    await loadServers()
    if (dialogVisible.value) {
      form.hostKeyFingerprint = data.fingerprint || form.hostKeyFingerprint
    }
  } catch (error) {
    const code = apiErrorCode(error)
    const payload = apiErrorPayload(error)
    if (code === 'HOST_KEY_UNTRUSTED' && payload?.fingerprint) {
      try {
        await ElMessageBox.confirm(
          `首次连接，服务器指纹为：\n${payload.fingerprint}\n\n确认信任并保存该指纹？`,
          '信任主机指纹',
          { type: 'warning', confirmButtonText: '信任并保存', cancelButtonText: '取消' },
        )
        await testServer(row, true)
        return
      } catch {
        testMessage.value = '已取消信任指纹'
        testOk.value = false
        return
      }
    }
    testOk.value = false
    testMessage.value = apiError(error)
    testResult.value = payload || null
    ElMessage.error(apiError(error))
  } finally {
    testing.value = false
  }
}

async function removeServer(row: any) {
  try {
    await ElMessageBox.confirm(`确定删除服务器「${row.name}」？`, '删除确认', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    await api.delete(`/servers/${row.id}`)
    ElMessage.success('已删除')
    await loadServers()
  } catch (error) {
    ElMessage.error(apiError(error))
  }
}

onMounted(loadServers)
</script>

<style scoped>
.mb-12 {
  margin-bottom: 12px;
}
</style>
