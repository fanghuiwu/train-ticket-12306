<script setup>
import { ref, reactive, onMounted, onUnmounted, computed, watch } from 'vue'
import TicketCounter from './components/TicketCounter.vue'
import CountdownTimer from './components/CountdownTimer.vue'
import FilterBar from './components/FilterBar.vue'
import TrainCard from './components/TrainCard.vue'
import ConfirmModal from './components/ConfirmModal.vue'
import LoginPage from './views/LoginPage.vue'
import Login12306Page from './views/Login12306Page.vue'
import OrdersPage from './views/OrdersPage.vue'
import GrabPage from './views/GrabPage.vue'
import { ticketAPI } from './api/ticket'
import { grabAPI } from './api/grab'
import { auth, logout as doLogout, isLoggedIn } from './stores/auth'
import { check12306Status, set12306LoggedIn } from './stores/train12306'
import { authAPI } from './api/auth'
import { normalizeTicket, totalAvailable, todayISO, computeSaleTime } from './utils/format'

const filters = reactive({
  from: '北京',
  to: '上海',
  date: todayISO(),
})

const trains = ref([])
const loading = ref(false)
const errorMsg = ref('')

// 视图切换：home / login / login12306 / orders
const currentView = ref('home')

const totalTickets = computed(() => totalAvailable(trains.value))

async function search() {
  if (!filters.from || !filters.to) {
    errorMsg.value = '请选择出发地和目的地'
    return
  }
  loading.value = true
  errorMsg.value = ''
  trains.value = []
  try {
    const res = await ticketAPI.search(filters.from, filters.to, filters.date)
    if (res.success && res.data) {
      trains.value = res.data.map(normalizeTicket)
    } else {
      errorMsg.value = res.message || '未查询到车次'
    }
  } catch (e) {
    errorMsg.value = `查询失败：${e.response?.data?.detail || e.message}`
  } finally {
    loading.value = false
  }
}

function applyFilters(f) {
  Object.assign(filters, f)
}

// 经停站里重选到达站：更新筛选并重新查询（FilterBar 输入框会自动同步）
function onReselectArrival(station) {
  if (!station || station === filters.to) return
  filters.to = station
  search()
}

// 抢票开售倒计时目标：取所有 running 任务里开售最早的那班车
// 开售时刻 = 发车日期 - 14 天 的 10:00（见 utils/format.js 的 computeSaleTime）
const saleTarget = ref(null)  // { iso, label, expired } 或 null
let grabPoll = null

function trainLabel(task) {
  const ts = task.config.trains || []
  let code = ts[0] || ''
  if (ts.length > 1) code = `${ts[0]} 等${ts.length}车`
  const parts = [code, task.config.from_station].filter(Boolean)
  if (task.config.date) parts.push(task.config.date.slice(5)) // MM-DD
  return parts.join(' · ')
}

async function loadSaleTarget() {
  if (!isLoggedIn()) { saleTarget.value = null; return }
  try {
    const tasks = await grabAPI.list() || []
    const running = tasks.filter((t) => ['running','waiting','hb_waiting'].includes(t.status))
    if (!running.length) { saleTarget.value = null; return }
    const computed = running
      .map((t) => ({ t, s: computeSaleTime(t.config) }))
      .filter((x) => x.s)                                  // 能算出开售时间
      .sort((a, b) => a.s.time - b.s.time)                  // 最早优先
    if (!computed.length) { saleTarget.value = null; return }
    // 优先选未来最早的开售；若都已开售，取最早那个并标记“抢票中”
    const pick = computed.find((x) => !x.s.isPast) || computed[0]
    saleTarget.value = {
      iso: pick.s.time.toISOString(),
      label: trainLabel(pick.t),
      expired: pick.s.isPast,
    }
  } catch (e) {
    // 401 已被 client 拦截器处理（会登出），这里吞掉并清空目标
    saleTarget.value = null
  }
}

// 顶栏与导航
const navItems = [
  { key: 'home', label: '首页' },
  { key: 'grab', label: '自动抢票' },
  { key: 'orders', label: '我的订单' },
  { key: 'login12306', label: '12306账号' },
  { key: 'help', label: '帮助' },
]

function go(view) {
  if (view === 'help') {
    alert('使用帮助：\n1. 选择出发地/目的地/日期后点查询\n2. 抢票前请先登录系统账号并登录12306账号\n3. 在12306账号页可扫码/密码/Cookie登录\n4. 自动抢票页可配置多车次多席别，后端持续抢票')
    return
  }
  if ((view === 'orders' || view === 'login12306' || view === 'grab') && !isLoggedIn()) {
    currentView.value = 'login'
    return
  }
  currentView.value = view
}

function handleLogout() {
  // 通知后端注销 token（失败不阻塞前端登出）
  authAPI.logout().catch(() => {})
  doLogout()
  currentView.value = 'home'
}

// 抢票模态
const modalVisible = ref(false)
const selectedTrain = ref(null)

function openGrab(train) {
  if (!isLoggedIn()) {
    currentView.value = 'login'
    return
  }
  selectedTrain.value = train
  modalVisible.value = true
}

function closeGrab() {
  modalVisible.value = false
}

// 子视图事件
function onLoginSuccess() {
  currentView.value = 'home'
  check12306Status()
}
function onLogin12306Done() {
  currentView.value = 'home'
}

// 抢票成功：关闭弹窗并跳转到订单页查看新订单
function onBooked() {
  modalVisible.value = false
  currentView.value = 'orders'
}

// 系统登出（手动或 401 触发）时同步清空 12306 登录态，避免下个用户看到陈旧数据
watch(isLoggedIn, (v) => {
  if (!v) set12306LoggedIn(false)
})

onMounted(() => {
  search()
  if (isLoggedIn()) {
    check12306Status()
    loadSaleTarget()
  }
  grabPoll = setInterval(loadSaleTarget, 15000)
})
onUnmounted(() => { if (grabPoll) clearInterval(grabPoll) })

// 切回首页时立即重拉（任务可能在“自动抢票”页新建/取消）
watch(currentView, (v) => { if (v === 'home') loadSaleTarget() })
</script>

<template>
  <div class="app-container">
    <!-- Top nav bar -->
    <header class="top-bar">
      <div class="top-bar-inner">
        <div class="logo">
          <span class="logo-icon">🚄</span>
          <span class="logo-text">智能抢票</span>
        </div>
        <nav class="top-nav">
          <a
            v-for="item in navItems" :key="item.key"
            href="#"
            class="nav-link"
            :class="{ active: currentView === item.key }"
            @click.prevent="go(item.key)"
          >{{ item.label }}</a>
        </nav>
        <div class="top-user">
          <template v-if="isLoggedIn()">
            <span class="user-name">👤 {{ auth.user?.username }}</span>
            <button class="logout-btn" @click="handleLogout">退出</button>
          </template>
          <template v-else>
            <button class="login-btn" @click="currentView = 'login'">登录 / 注册</button>
          </template>
        </div>
      </div>
    </header>

    <!-- 子视图：登录 -->
    <LoginPage
      v-if="currentView === 'login'"
      @success="onLoginSuccess"
      @close="currentView = 'home'"
    />

    <!-- 子视图：12306 登录 -->
    <Login12306Page
      v-else-if="currentView === 'login12306'"
      @done="onLogin12306Done"
      @close="currentView = 'home'"
    />

    <!-- 子视图：订单 -->
    <OrdersPage
      v-else-if="currentView === 'orders'"
      @close="currentView = 'home'"
    />

    <!-- 子视图：自动抢票 -->
    <GrabPage
      v-else-if="currentView === 'grab'"
      @close="currentView = 'home'"
    />

    <!-- 主视图：首页 -->
    <template v-else>
      <!-- Hero Section -->
      <div class="hero-section">
        <div class="hero-bg"></div>
        <div class="hero-content">
          <TicketCounter :count="totalTickets" />
          <div class="hero-divider"></div>
          <CountdownTimer
            :target="saleTarget?.iso || ''"
            :label="saleTarget?.label || ''"
            :expired="saleTarget?.expired || false"
          />
        </div>
      </div>

      <!-- Filter Bar -->
      <div class="section">
        <FilterBar :filters="filters" @update:filters="applyFilters" @search="search" />
      </div>

      <!-- Train List -->
      <div class="section train-list-section">
        <div class="section-header">
          <div class="header-left">
            <h3 class="section-title">实时车次</h3>
            <span class="section-badge">{{ trains.length }}趟可选</span>
          </div>
          <div class="header-right">
            <span class="sort-hint">{{ filters.from }} → {{ filters.to }} · {{ filters.date }}</span>
          </div>
        </div>

        <div v-if="loading" class="loading-state">
          <div class="spinner"></div>
          <p>正在查询真实余票...</p>
        </div>

        <div v-else-if="errorMsg" class="empty-state">
          <span class="empty-icon">🔍</span>
          <p>{{ errorMsg }}</p>
        </div>

        <TransitionGroup v-else name="list" tag="div">
          <TrainCard
            v-for="train in trains"
            :key="train.id"
            :train="train"
            :date="filters.date"
            @grab="openGrab"
            @reselect="onReselectArrival"
          />
        </TransitionGroup>

        <div v-if="!loading && !errorMsg && trains.length === 0" class="empty-state">
          <span class="empty-icon">🔍</span>
          <p>暂无符合条件的车次</p>
        </div>
      </div>
    </template>

    <!-- Footer -->
    <footer class="site-footer">
      <div class="footer-inner">
        <span>© 2026 智能抢票系统</span>
        <span class="footer-dot">·</span>
        <a href="#">服务协议</a>
        <span class="footer-dot">·</span>
        <a href="#">隐私政策</a>
        <span class="footer-dot">·</span>
        <span class="backend-status">后端 localhost:8000</span>
      </div>
    </footer>

    <!-- Confirm Modal -->
    <ConfirmModal
      :visible="modalVisible"
      :train="selectedTrain"
      :date="filters.date"
      @close="closeGrab"
      @booked="onBooked"
    />
  </div>
</template>

<style scoped>
.app-container {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
}

.top-bar {
  background: rgba(10, 14, 39, 0.95);
  backdrop-filter: blur(20px);
  border-bottom: 1px solid rgba(255, 255, 255, 0.06);
  position: sticky;
  top: 0;
  z-index: 100;
}
.top-bar-inner {
  max-width: 1200px;
  margin: 0 auto;
  display: flex;
  align-items: center;
  padding: 0 24px;
  height: 56px;
}
.logo { display: flex; align-items: center; gap: 8px; margin-right: 40px; }
.logo-icon { font-size: 24px; }
.logo-text {
  font-size: 18px; font-weight: 700; letter-spacing: 2px;
  background: linear-gradient(135deg, var(--neon-cyan), var(--neon-purple));
  -webkit-background-clip: text; -webkit-text-fill-color: transparent; background-clip: text;
}
.top-nav { display: flex; gap: 24px; flex: 1; }
.nav-link {
  color: var(--text-secondary); text-decoration: none; font-size: 14px;
  transition: color 0.2s; padding: 4px 0; border-bottom: 2px solid transparent;
}
.nav-link:hover { color: var(--text-primary); border-bottom-color: var(--neon-purple); }
.nav-link.active { color: var(--neon-cyan); border-bottom-color: var(--neon-cyan); }
.top-user { display: flex; align-items: center; gap: 10px; color: var(--text-secondary); font-size: 14px; }
.user-name { font-size: 14px; }
.login-btn, .logout-btn {
  padding: 6px 16px; border-radius: 16px; border: 1px solid rgba(255,255,255,0.15);
  background: rgba(255,255,255,0.04); color: var(--text-primary); font-size: 13px;
  cursor: pointer; font-family: inherit; transition: all 0.2s;
}
.login-btn:hover { border-color: var(--neon-cyan); color: var(--neon-cyan); }
.logout-btn:hover { border-color: var(--neon-red); color: var(--neon-red); }

.hero-section { position: relative; padding: 0; overflow: hidden; }
.hero-bg {
  position: absolute; inset: 0;
  background:
    radial-gradient(ellipse at 30% 20%, rgba(123, 47, 255, 0.3) 0%, transparent 50%),
    radial-gradient(ellipse at 70% 80%, rgba(0, 240, 255, 0.15) 0%, transparent 50%),
    linear-gradient(180deg, #0f1535 0%, #0a0e27 100%);
  z-index: 0;
}
.hero-content {
  position: relative; z-index: 1; display: flex; align-items: stretch;
  max-width: 1000px; margin: 0 auto; padding: 20px 24px 10px;
}
.hero-divider {
  width: 1px;
  background: linear-gradient(180deg, transparent, rgba(255,255,255,0.1), rgba(255,255,255,0.15), rgba(255,255,255,0.1), transparent);
  margin: 20px 0; flex-shrink: 0;
}

.section { padding: 16px 0; }
.section-header {
  display: flex; align-items: center; justify-content: space-between;
  padding: 0 24px; margin-bottom: 14px;
}
.header-left { display: flex; align-items: center; gap: 12px; }
.section-title { font-size: 18px; font-weight: 700; letter-spacing: 1px; }
.section-badge {
  font-size: 12px; padding: 4px 12px; border-radius: 10px;
  background: rgba(123, 47, 255, 0.2); color: var(--neon-purple);
}
.header-right { font-size: 13px; color: var(--text-muted); }
.train-list-section { flex: 1; padding: 0 24px; }

.loading-state { text-align: center; padding: 60px 0; color: var(--text-muted); }
.spinner {
  width: 36px; height: 36px; margin: 0 auto 16px;
  border: 3px solid rgba(255,255,255,0.1);
  border-top-color: var(--neon-cyan);
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }

.empty-state { text-align: center; padding: 60px 0; color: var(--text-muted); }
.empty-icon { font-size: 48px; display: block; margin-bottom: 16px; }
.empty-state p { font-size: 15px; }

.site-footer { border-top: 1px solid rgba(255, 255, 255, 0.06); padding: 20px 24px; margin-top: 20px; }
.footer-inner {
  max-width: 1200px; margin: 0 auto; display: flex; align-items: center;
  justify-content: center; gap: 8px; font-size: 13px; color: var(--text-muted);
  flex-wrap: wrap;
}
.footer-inner a { color: var(--text-secondary); text-decoration: none; }
.footer-inner a:hover { color: var(--text-primary); }
.footer-dot { color: rgba(255,255,255,0.15); }
.backend-status { color: var(--neon-green); }

.list-enter-active { transition: all 0.4s ease; }
.list-leave-active { transition: all 0.3s ease; }
.list-enter-from { opacity: 0; transform: translateY(20px); }
.list-leave-to { opacity: 0; transform: translateX(-30px); }

@media (max-width: 768px) {
  .hero-content { flex-direction: column; }
  .hero-divider { width: 100%; height: 1px; margin: 0 24px; }
  .top-nav { display: none; }
}
</style>
