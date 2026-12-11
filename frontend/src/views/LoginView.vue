<template>
  <div class="login-page">
    <div class="login-card">
      <div class="login-brand">
        <el-icon :size="28"><UploadFilled /></el-icon>
        <div>
          <h1>文件传输与换包平台</h1>
          <p>SSH / SFTP 内网部署工具</p>
        </div>
      </div>
      <el-form :model="form" label-position="top" @submit.prevent="submit">
        <el-form-item label="用户名">
          <el-input v-model="form.username" autocomplete="username" placeholder="admin" />
        </el-form-item>
        <el-form-item label="密码">
          <el-input
            v-model="form.password"
            type="password"
            show-password
            autocomplete="current-password"
            placeholder="请输入密码"
            @keyup.enter="submit"
          />
        </el-form-item>
        <el-button type="primary" class="login-btn" :loading="loading" @click="submit">
          登录
        </el-button>
      </el-form>
      <p class="muted hint">
        首次启动默认账号：admin / admin123。请通过 ADMIN_USERNAME、ADMIN_PASSWORD 修改。
      </p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { UploadFilled } from '@element-plus/icons-vue'
import { useAuthStore } from '../stores/auth'
import { apiError } from '../api/client'

const auth = useAuthStore()
const router = useRouter()
const route = useRoute()
const loading = ref(false)
const form = reactive({ username: 'admin', password: '' })

async function submit() {
  if (!form.username || !form.password) {
    ElMessage.warning('请输入用户名和密码')
    return
  }
  loading.value = true
  try {
    await auth.login(form.username, form.password)
    ElMessage.success('登录成功')
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/workbench'
    router.push(redirect)
  } catch (error) {
    ElMessage.error(apiError(error))
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: radial-gradient(circle at 20% 20%, #1e3a8a 0, #0f172a 42%, #020617 100%);
}
.login-card {
  width: 420px;
  background: #fff;
  padding: 34px;
  border-radius: 16px;
  box-shadow: 0 24px 60px rgba(0, 0, 0, 0.35);
}
.login-brand {
  display: flex;
  gap: 14px;
  align-items: center;
  margin-bottom: 28px;
  color: #1d4ed8;
}
.login-brand h1 {
  font-size: 20px;
  margin: 0;
  color: #0f172a;
}
.login-brand p {
  margin: 4px 0 0;
  color: #64748b;
  font-size: 13px;
}
.login-btn {
  width: 100%;
  margin-top: 6px;
}
.hint {
  margin-top: 18px;
  line-height: 1.6;
}
</style>
