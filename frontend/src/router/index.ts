import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '../stores/auth'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', component: () => import('../views/LoginView.vue') },
    {
      path: '/',
      component: () => import('../layouts/MainLayout.vue'),
      children: [
        { path: '', redirect: '/workbench' },
        { path: 'workbench', component: () => import('../views/WorkbenchView.vue') },
        { path: 'servers', component: () => import('../views/ServersView.vue') },
        { path: 'mappings', component: () => import('../views/MappingsView.vue') },
        { path: 'history', component: () => import('../views/HistoryView.vue') },
        { path: 'audit', component: () => import('../views/AuditView.vue') },
      ],
    },
  ],
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  if (!auth.ready) {
    await auth.load()
  }
  if (to.path === '/login') {
    return auth.isAuthenticated ? '/workbench' : true
  }
  if (!auth.isAuthenticated) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }
  return true
})

export default router
