<template>
  <el-container class="layout">
    <el-aside width="220px" class="aside">
      <div class="brand">
        <el-icon :size="20"><UploadFilled /></el-icon>
        <span>文件传输平台</span>
      </div>
      <el-menu :default-active="$route.path" router class="menu">
        <el-menu-item index="/workbench">
          <el-icon><Monitor /></el-icon>
          <span>传输工作台</span>
        </el-menu-item>
        <el-menu-item index="/servers">
          <el-icon><Connection /></el-icon>
          <span>服务器管理</span>
        </el-menu-item>
        <el-menu-item index="/mappings">
          <el-icon><Files /></el-icon>
          <span>包映射</span>
        </el-menu-item>
        <el-menu-item index="/history">
          <el-icon><Clock /></el-icon>
          <span>历史记录</span>
        </el-menu-item>
        <el-menu-item index="/audit">
          <el-icon><Document /></el-icon>
          <span>审计日志</span>
        </el-menu-item>
      </el-menu>
    </el-aside>
    <el-container>
      <el-header class="header">
        <div class="header-title">传输与换包</div>
        <div class="header-user">
          <span>{{ auth.user?.username }}</span>
          <el-tag size="small" effect="plain">{{ auth.user?.role }}</el-tag>
          <el-button text type="primary" @click="logout">
            <el-icon><SwitchButton /></el-icon>
            退出
          </el-button>
        </div>
      </el-header>
      <el-main class="main">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>

<script setup lang="ts">
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '../stores/auth'
import {
  Clock,
  Connection,
  Document,
  Files,
  Monitor,
  SwitchButton,
  UploadFilled,
} from '@element-plus/icons-vue'

const auth = useAuthStore()
const router = useRouter()

async function logout() {
  await auth.logout()
  ElMessage.success('已退出')
  router.push('/login')
}
</script>

<style scoped>
.layout {
  min-height: 100vh;
}
.aside {
  background: #0f172a;
  color: #e2e8f0;
}
.brand {
  height: 60px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 20px;
  font-weight: 700;
  letter-spacing: 0.3px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}
.menu {
  border-right: none;
  background: transparent;
  color: #cbd5e1;
}
.menu :deep(.el-menu-item) {
  color: #cbd5e1;
}
.menu :deep(.el-menu-item.is-active) {
  color: #fff;
  background: #1d4ed8;
}
.menu :deep(.el-menu-item:hover) {
  background: #1e293b;
}
.header {
  height: 60px;
  background: #fff;
  border-bottom: 1px solid #e5e7eb;
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.header-title {
  font-weight: 650;
  color: #334155;
}
.header-user {
  display: flex;
  align-items: center;
  gap: 10px;
  color: #475569;
}
.main {
  padding: 20px;
  background: #f4f7fb;
}
</style>
