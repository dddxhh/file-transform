<template>
  <div>
    <div class="page-title">
      <div>
        <h2>包映射</h2>
        <div class="muted">包名、匹配规则、每台服务器的远程目录/后缀、换包后命令</div>
      </div>
      <el-button type="primary" @click="openCreate">新增包映射</el-button>
    </div>

    <div class="card">
      <el-table :data="mappings" stripe>
        <el-table-column prop="packageName" label="包名" min-width="160">
          <template #default="{ row }">
            <div>{{ row.packageName }}</div>
            <div v-if="row.displayName" class="muted">{{ row.displayName }}</div>
          </template>
        </el-table-column>
        <el-table-column label="匹配规则" min-width="180">
          <template #default="{ row }">
            <el-tag size="small" effect="plain">{{ row.matchType }}</el-tag>
            <span class="mono">{{ row.matchValue }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="remoteFileName" label="远程文件名" min-width="150">
          <template #default="{ row }"><span class="mono">{{ row.remoteFileName }}</span></template>
        </el-table-column>
        <el-table-column label="服务器目标" min-width="220">
          <template #default="{ row }">
            <div v-for="target in row.targets" :key="target.id" class="target-line">
              <el-tag size="small" type="info">{{ serverName(target.serverId) }}</el-tag>
              <span class="mono">{{ target.remoteDir }}</span>
              <span class="mono muted">{{ target.suffix }}</span>
            </div>
            <span v-if="!row.targets.length" class="muted">未配置</span>
          </template>
        </el-table-column>
        <el-table-column label="命令" width="80">
          <template #default="{ row }">{{ row.commands.length }}</template>
        </el-table-column>
        <el-table-column label="启用" width="80">
          <template #default="{ row }">
            <el-tag size="small" :type="row.enabled ? 'success' : 'info'">
              {{ row.enabled ? '是' : '否' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="320" fixed="right">
          <template #default="{ row }">
            <div class="table-actions">
              <el-button size="small" @click="openEdit(row)">编辑</el-button>
              <el-button size="small" @click="openCopy(row)">复制</el-button>
              <el-button
                size="small"
                type="primary"
                plain
                :disabled="!row.targets.length || !row.commands.length"
                @click="pickCommandTarget(row)"
              >
                执行命令
              </el-button>
              <el-button size="small" type="danger" plain @click="removeMapping(row)">删除</el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog
      v-model="dialogVisible"
      :title="copyMode ? '复制包映射' : editingId ? '编辑包映射' : '新增包映射'"
      width="960px"
      destroy-on-close
    >
      <el-alert
        v-if="copyMode"
        class="mb-12"
        type="info"
        :closable="false"
        show-icon
        title="已复制原配置，包名自动生成且默认不启用。请确认包名、匹配规则、远程目录和命令后再保存。"
      />
      <el-form :model="form" label-position="top">
        <el-row :gutter="14">
          <el-col :span="8">
            <el-form-item label="包名" required>
              <el-input v-model="form.packageName" placeholder="order-service" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="显示名称">
              <el-input v-model="form.displayName" placeholder="订单服务" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="远程文件名" required>
              <el-input v-model="form.remoteFileName" placeholder="order-service.jar" />
            </el-form-item>
          </el-col>
          <el-col :span="6">
            <el-form-item label="匹配方式">
              <el-select v-model="form.matchType" style="width: 100%">
                <el-option label="精确" value="EXACT" />
                <el-option label="前缀" value="PREFIX" />
                <el-option label="正则" value="REGEX" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="10">
            <el-form-item label="匹配值" required>
              <el-input v-model="form.matchValue" placeholder="order-service" />
            </el-form-item>
          </el-col>
          <el-col :span="4">
            <el-form-item label="区分大小写">
              <el-switch v-model="form.caseSensitive" />
            </el-form-item>
          </el-col>
          <el-col :span="4">
            <el-form-item label="优先级">
              <el-input-number v-model="form.priority" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="6">
            <el-form-item label="备份超期提示（天）">
              <el-input-number v-model="form.backupWarnDays" :min="1" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="6">
            <el-form-item label="启用">
              <el-switch v-model="form.enabled" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="版本提取正则（可选）">
              <el-input v-model="form.versionRegex" placeholder="-(\d+\.\d+\.\d+)" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="备注">
          <el-input v-model="form.description" />
        </el-form-item>

        <el-divider content-position="left">服务器目标</el-divider>
        <div v-for="(target, index) in form.targets" :key="index" class="edit-row">
          <el-row :gutter="10" align="middle">
            <el-col :span="4">
              <el-select v-model="target.serverId" placeholder="服务器" style="width: 100%">
                <el-option
                  v-for="server in servers"
                  :key="server.id"
                  :label="server.name"
                  :value="server.id"
                />
              </el-select>
            </el-col>
            <el-col :span="7">
              <el-input v-model="target.remoteDir" placeholder="/opt/apps/order-service" />
            </el-col>
            <el-col :span="3">
              <el-input v-model="target.suffix" placeholder=".new" />
            </el-col>
            <el-col :span="3">
              <el-select v-model="target.verifyMode" style="width: 100%">
                <el-option label="大小校验" value="size" />
                <el-option label="sha256" value="sha256" />
              </el-select>
            </el-col>
            <el-col :span="3">
              <el-select v-model="target.onCommandFailure" style="width: 100%">
                <el-option label="失败保留" value="keep" />
                <el-option label="失败回滚" value="rollback" />
              </el-select>
            </el-col>
            <el-col :span="2">
              <el-button type="danger" text @click="form.targets.splice(index, 1)">删除</el-button>
            </el-col>
          </el-row>
          <el-row :gutter="10" class="sub-row">
            <el-col :span="5">
              <el-checkbox v-model="target.allowFirstDeploy">允许首次发布</el-checkbox>
            </el-col>
            <el-col :span="6">
              <el-input v-model="target.fileMode" placeholder="文件权限，如 0644（可选）" />
            </el-col>
          </el-row>
        </div>
        <el-button type="primary" plain size="small" @click="addTarget">添加服务器目标</el-button>

        <el-divider content-position="left">换包后命令（按顺序执行）</el-divider>
        <div class="muted command-hint">
          “工作目录”是命令执行时的当前目录；留空表示使用该服务器目标配置的远程目录。
          例如 docker-compose.yml 在 /opt/apps/order-service，就留空；在 /opt/compose 就填 /opt/compose。
        </div>
        <div v-for="(command, index) in form.commands" :key="index" class="command-edit">
          <el-row :gutter="10" align="middle">
            <el-col :span="3">
              <el-input v-model="command.name" placeholder="restart" />
            </el-col>
            <el-col :span="13">
              <el-input v-model="command.command" placeholder="docker compose up -d --force-recreate order-service" />
            </el-col>
            <el-col :span="4">
              <el-input v-model="command.workdir" placeholder="工作目录（留空=远程目录）" />
            </el-col>
            <el-col :span="2">
              <el-input-number v-model="command.timeoutSec" :min="1" controls-position="right" style="width: 100%" />
            </el-col>
            <el-col :span="2">
              <el-button type="danger" text @click="form.commands.splice(index, 1)">删除</el-button>
            </el-col>
          </el-row>
          <el-row class="sub-row">
            <el-col :span="12">
              <el-checkbox v-model="command.continueOnError">失败后继续下一条</el-checkbox>
            </el-col>
          </el-row>
        </div>
        <el-button type="primary" plain size="small" @click="addCommand">添加命令</el-button>
      </el-form>

      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="commandPickVisible" title="选择执行命令的服务器" width="420px">
      <el-select v-model="commandPickServerId" style="width: 100%" placeholder="请选择服务器">
        <el-option
          v-for="target in commandPickTargets"
          :key="target.serverId"
          :label="serverName(target.serverId)"
          :value="target.serverId"
        />
      </el-select>
      <template #footer>
        <el-button @click="commandPickVisible = false">取消</el-button>
        <el-button type="primary" @click="openCommandDialog">执行</el-button>
      </template>
    </el-dialog>

    <CommandRunDialog
      v-model:visible="commandDialogVisible"
      :server-id="commandDialogProps.serverId"
      :mapping-id="commandDialogProps.mappingId"
    />
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api, apiError } from '../api/client'
import CommandRunDialog from '../components/CommandRunDialog.vue'

const mappings = ref<any[]>([])
const servers = ref<any[]>([])
const dialogVisible = ref(false)
const editingId = ref('')
const copyMode = ref(false)
const saving = ref(false)
const commandPickVisible = ref(false)
const commandPickTargets = ref<any[]>([])
const commandPickServerId = ref('')
const commandPickMappingId = ref('')
const commandDialogVisible = ref(false)
const commandDialogProps = ref({ serverId: '', mappingId: '' })

const emptyTarget = () => ({
  serverId: '',
  remoteDir: '',
  suffix: '.new',
  allowFirstDeploy: true,
  onCommandFailure: 'keep',
  verifyMode: 'size',
  fileMode: '',
})
const emptyCommand = () => ({
  name: 'restart',
  command: '',
  workdir: '',
  timeoutSec: 120,
  continueOnError: false,
  enabled: true,
})
const emptyForm = () => ({
  packageName: '',
  displayName: '',
  matchType: 'PREFIX',
  matchValue: '',
  caseSensitive: false,
  priority: 0,
  remoteFileName: '',
  versionRegex: '',
  backupWarnDays: 3,
  enabled: true,
  description: '',
  targets: [emptyTarget()],
  commands: [emptyCommand()],
})
const form = reactive<any>(emptyForm())

function serverName(serverId: string) {
  return servers.value.find((server) => server.id === serverId)?.name || serverId
}

async function loadAll() {
  try {
    const [mappingRes, serverRes] = await Promise.all([api.get('/mappings'), api.get('/servers')])
    mappings.value = mappingRes.data
    servers.value = serverRes.data
  } catch (error) {
    ElMessage.error(apiError(error))
  }
}

function setForm(data: any) {
  for (const key of Object.keys(form)) {
    delete form[key]
  }
  Object.assign(form, data)
}

function uniqueCopyName(baseName: string) {
  const existing = new Set(mappings.value.map((item) => item.packageName))
  for (let index = 1; index < 1000; index++) {
    const candidate = index === 1 ? `${baseName}-copy` : `${baseName}-copy${index}`
    if (!existing.has(candidate)) return candidate
  }
  return `${baseName}-copy-${Date.now()}`
}

function openCreate() {
  copyMode.value = false
  editingId.value = ''
  setForm(emptyForm())
  dialogVisible.value = true
}

function openEdit(row: any) {
  copyMode.value = false
  editingId.value = row.id
  setForm(JSON.parse(JSON.stringify(row)))
  dialogVisible.value = true
}

function openCopy(row: any) {
  copyMode.value = true
  editingId.value = ''
  const source = JSON.parse(JSON.stringify(row))
  const packageName = uniqueCopyName(source.packageName)
  const clone = {
    ...emptyForm(),
    packageName,
    displayName: `${source.displayName || source.packageName}（副本）`,
    matchType: source.matchType,
    matchValue: source.matchType === 'PREFIX' ? packageName : source.matchValue,
    caseSensitive: source.caseSensitive,
    priority: source.priority,
    remoteFileName: source.remoteFileName,
    versionRegex: source.versionRegex || '',
    backupWarnDays: source.backupWarnDays ?? 3,
    enabled: false,
    description: source.description || '',
    targets: (source.targets || []).map((target: any) => ({
      serverId: target.serverId,
      remoteDir: target.remoteDir,
      suffix: target.suffix,
      allowFirstDeploy: target.allowFirstDeploy,
      onCommandFailure: target.onCommandFailure,
      verifyMode: target.verifyMode,
      fileMode: target.fileMode || '',
    })),
    commands: (source.commands || []).map((command: any) => ({
      name: command.name,
      command: command.command,
      workdir: command.workdir || '',
      timeoutSec: command.timeoutSec,
      continueOnError: command.continueOnError,
      enabled: command.enabled !== false,
    })),
  }
  setForm(clone)
  dialogVisible.value = true
  ElMessage.info('已复制配置，保存前请确认包名和匹配规则')
}

function addTarget() {
  form.targets.push(emptyTarget())
}

function addCommand() {
  form.commands.push(emptyCommand())
}

async function save() {
  if (!form.packageName || !form.matchValue || !form.remoteFileName) {
    ElMessage.warning('请填写包名、匹配值和远程文件名')
    return
  }
  if (!form.targets.length) {
    ElMessage.warning('至少配置一个服务器目标')
    return
  }
  if (form.targets.some((target: any) => !target.serverId || !target.remoteDir)) {
    ElMessage.warning('请补全服务器目标的服务器和远程目录')
    return
  }
  if (form.commands.some((command: any) => !command.name || !command.command)) {
    ElMessage.warning('请补全命令名称和命令内容')
    return
  }
  saving.value = true
  try {
    const payload = JSON.parse(JSON.stringify(form))
    if (editingId.value) {
      await api.put(`/mappings/${editingId.value}`, payload)
    } else {
      await api.post('/mappings', payload)
    }
    ElMessage.success('已保存')
    dialogVisible.value = false
    copyMode.value = false
    await loadAll()
  } catch (error) {
    ElMessage.error(apiError(error))
  } finally {
    saving.value = false
  }
}

async function removeMapping(row: any) {
  try {
    await ElMessageBox.confirm(`确定删除包映射「${row.packageName}」？`, '删除确认', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    await api.delete(`/mappings/${row.id}`)
    ElMessage.success('已删除')
    await loadAll()
  } catch (error) {
    ElMessage.error(apiError(error))
  }
}

function pickCommandTarget(row: any) {
  commandPickTargets.value = row.targets
  commandPickServerId.value = row.targets[0]?.serverId || ''
  commandPickMappingId.value = row.id
  commandPickVisible.value = true
}

function openCommandDialog() {
  if (!commandPickServerId.value) {
    ElMessage.warning('请选择服务器')
    return
  }
  commandDialogProps.value = {
    serverId: commandPickServerId.value,
    mappingId: commandPickMappingId.value,
  }
  commandPickVisible.value = false
  commandDialogVisible.value = true
}

onMounted(loadAll)
</script>

<style scoped>
.target-line {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 4px;
  flex-wrap: wrap;
}
.edit-row {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 10px;
  margin-bottom: 10px;
}
.sub-row {
  margin-top: 8px;
}
.command-edit {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 10px;
  margin-bottom: 10px;
}
.command-hint {
  margin: -4px 0 10px;
  line-height: 1.6;
}
</style>
