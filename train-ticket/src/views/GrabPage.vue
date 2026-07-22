<script setup>
import { ref, reactive, onMounted, onUnmounted, computed, watch } from 'vue'
import { grabAPI } from '../api/grab'
import { ticketAPI } from '../api/ticket'
import { train12306, check12306Status, loadPassengers } from '../stores/train12306'
import { isLoggedIn } from '../stores/auth'
import { generateDateOptions, normalizeTicket, todayISO } from '../utils/format'

const emit = defineEmits(['close'])

const dateOptions = generateDateOptions(60)

// 表单
const form = reactive({
  from: '北京',
  to: '上海',
  date: todayISO(),
  interval: 5,
  deadline: '',
  trains: [],       // 选中的车次代码
  seats: [],        // 选中的席别（有序）
  passengers: [],   // 选中的乘客 index
})

// 车次查询结果
const searchedTrains = ref([])
const searching = ref(false)
const searchMsg = ref('')

// 席别候选（查询结果里出现过的席别去重）
const seatCandidates = computed(() => {
  const set = new Set()
  for (const t of searchedTrains.value) {
    for (const s of t.seats) set.add(s.seat_type)
  }
  return [...set]
})

async function searchTrains() {
  if (!form.from || !form.to) { searchMsg.value = '请填写出发地和目的地'; return }
  searching.value = true
  searchMsg.value = ''
  searchedTrains.value = []
  try {
    const res = await ticketAPI.search(form.from, form.to, form.date)
    if (res.success && res.data) {
      searchedTrains.value = res.data.map(normalizeTicket)
      if (!searchedTrains.value.length) searchMsg.value = '未查到车次'
    } else {
      searchMsg.value = res.message || '查询失败'
    }
  } catch (e) {
    searchMsg.value = e.response?.data?.detail || e.message
  } finally {
    searching.value = false
  }
}

function toggleTrain(code) {
  const i = form.trains.indexOf(code)
  if (i >= 0) form.trains.splice(i, 1)
  else form.trains.push(code)
}

function toggleSeat(name) {
  const i = form.seats.indexOf(name)
  if (i >= 0) form.seats.splice(i, 1)
  else form.seats.push(name)  // 保持勾选顺序=优先级
}

function togglePassenger(idx) {
  const i = form.passengers.indexOf(idx)
  if (i >= 0) form.passengers.splice(i, 1)
  else form.passengers.push(idx)
}

// 创建任务
const creating = ref(false)
const createMsg = ref('')

async function createTask() {
  createMsg.value = ''
  if (!form.trains.length) { createMsg.value = '请至少选择一个车次'; return }
  if (!form.seats.length) { createMsg.value = '请至少选择一个席别'; return }
  if (!form.passengers.length) { createMsg.value = '请至少选择一个乘客'; return }
  if (!train12306.loggedIn) { createMsg.value = '请先在「12306账号」页登录'; return }

  creating.value = true
  try {
    const passengers = form.passengers.map((i) => {
      const p = train12306.passengers[i]
      return {
        name: p.name,
        id_type: p.id_type || '身份证',
        id_type_code: p.id_type_code || '1',
        id_number: p.id_number,
        phone: p.phone || '',
        passenger_type: p.passenger_type || '1',
        allEncStr: p.allEncStr || '',
      }
    })
    const config = {
      from_station: form.from,
      to_station: form.to,
      date: form.date,
      trains: form.trains,
      seats: form.seats,
      passengers,
      interval: form.interval,
      deadline: form.deadline || null,
    }
    await grabAPI.create(config)
    createMsg.value = '任务已创建，正在后台抢票'
    // 重置选择，刷新列表
    form.trains = []
    form.seats = []
    form.passengers = []
    await loadTasks()
  } catch (e) {
    createMsg.value = e.response?.data?.detail || e.message
  } finally {
    creating.value = false
  }
}

// 任务列表
const tasks = ref([])
let pollTimer = null

function startPoll() {
  if (pollTimer) return
  pollTimer = setInterval(loadTasks, 3000)
}
function stopPoll() {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
}

async function loadTasks() {
  try {
    const res = await grabAPI.list()
    tasks.value = res || []
  } catch (e) { /* ignore */ }
}

async function cancelTask(id) {
  if (!confirm('确定取消该抢票任务？')) return
  try {
    await grabAPI.cancel(id)
    await loadTasks()
  } catch (e) { alert(e.response?.data?.detail || e.message) }
}

const hasRunning = computed(() => tasks.value.some((t) => ['running','waiting','hb_waiting'].includes(t.status)))

onMounted(async () => {
  await check12306Status()
  if (train12306.loggedIn) loadPassengers()
  await loadTasks()
  if (hasRunning.value) startPoll()
})
onUnmounted(stopPoll)

// 仅在有运行中任务时轮询，无任务或全部终态时暂停
watch(hasRunning, (v) => { v ? startPoll() : stopPoll() })
// 会话过期（401 触发登出）时返回首页
watch(isLoggedIn, (v) => { if (!v) emit('close') })

const statusMap = {
  waiting: { text: '等待开售', color: 'var(--neon-orange)' },
  running: { text: '抢票中', color: 'var(--neon-cyan)' },
  hb_waiting: { text: '候补中', color: 'var(--neon-yellow)' },
  success: { text: '成功', color: 'var(--neon-green)' },
  cancelled: { text: '已取消', color: 'var(--text-muted)' },
  failed: { text: '失败', color: 'var(--neon-red)' },
  pending: { text: '等待', color: 'var(--neon-orange)' },
}
</script>

<template>
  <div class="page-overlay">
    <div class="card">
      <button class="close-btn" @click="emit('close')">&times;</button>
      <h2 class="title">⚡ 自动抢票</h2>
      <p class="sub">配置后任务在后端持续运行，关掉浏览器也会继续抢，直到成功或取消</p>

      <!-- 创建表单 -->
      <div class="form-section">
        <div class="form-title">新建抢票任务</div>

        <div class="row">
          <div class="field">
            <label>出发站</label>
            <input v-model="form.from" placeholder="如 北京" />
          </div>
          <div class="field">
            <label>到达站</label>
            <input v-model="form.to" placeholder="如 上海" />
          </div>
          <div class="field">
            <label>日期</label>
            <select v-model="form.date">
              <option v-for="d in dateOptions" :key="d.value" :value="d.value">{{ d.label }}</option>
            </select>
          </div>
        </div>

        <div class="row">
          <div class="field">
            <label>查询间隔（秒）</label>
            <input v-model.number="form.interval" type="number" min="3" max="120" />
          </div>
          <div class="field">
            <label>截止时间（选填）</label>
            <input v-model="form.deadline" type="datetime-local" />
          </div>
          <div class="field search-btn-col">
            <button class="query-btn" :disabled="searching" @click="searchTrains">
              {{ searching ? '查询中...' : '查询车次' }}
            </button>
          </div>
        </div>

        <p v-if="searchMsg" class="hint">{{ searchMsg }}</p>

        <!-- 车次多选 -->
        <div v-if="searchedTrains.length" class="block">
          <div class="block-label">选择监控车次（可多选）</div>
          <div class="train-grid">
            <div
              v-for="t in searchedTrains" :key="t.id"
              class="train-chip"
              :class="{ active: form.trains.includes(t.code) }"
              @click="toggleTrain(t.code)"
            >
              <span class="tc-code">{{ t.code }}</span>
              <span class="tc-time">{{ t.depTime }}→{{ t.arrTime }}</span>
            </div>
          </div>
        </div>

        <!-- 席别多选 -->
        <div v-if="seatCandidates.length" class="block">
          <div class="block-label">选择席别（按勾选顺序为优先级）</div>
          <div class="seat-row">
            <div
              v-for="s in seatCandidates" :key="s"
              class="seat-chip"
              :class="{ active: form.seats.includes(s) }"
              @click="toggleSeat(s)"
            >{{ s }}</div>
          </div>
        </div>

        <!-- 乘客多选 -->
        <div class="block">
          <div class="block-label">
            选择乘客
            <span v-if="!train12306.loggedIn" class="warn">（未登录12306，请先登录）</span>
            <span v-else-if="!train12306.passengers.length" class="warn">（无常用乘客）</span>
          </div>
          <div class="seat-row">
            <div
              v-for="(p, i) in train12306.passengers" :key="i"
              class="seat-chip"
              :class="{ active: form.passengers.includes(i) }"
              @click="togglePassenger(i)"
            >{{ p.name }}</div>
          </div>
        </div>

        <p v-if="createMsg" class="hint" :class="{ ok: createMsg.includes('已创建') }">{{ createMsg }}</p>

        <button class="create-btn" :disabled="creating || !train12306.loggedIn" @click="createTask">
          {{ creating ? '创建中...' : '创建抢票任务' }}
        </button>
      </div>

      <!-- 任务列表 -->
      <div class="tasks-section">
        <div class="form-title">抢票任务 ({{ tasks.length }})</div>
        <div v-if="hasRunning" class="live-hint">● 实时刷新中</div>

        <div v-if="!tasks.length" class="empty">暂无任务，上方创建一个吧</div>

        <div v-else class="task-list">
          <div v-for="t in tasks" :key="t.task_id" class="task-card">
            <div class="task-top">
              <span class="task-status" :style="{ color: (statusMap[t.status]||{}).color }">
                {{ (statusMap[t.status]||{}).text || t.status }}
              </span>
              <span class="task-route">{{ t.config.from_station }} → {{ t.config.to_station }}</span>
              <span class="task-date">{{ t.config.date }}</span>
            </div>
            <div class="task-mid">
              <span>监控 {{ t.config.trains.length }} 车</span>
              <span>席别 {{ t.config.seats.join('/') }}</span>
              <span>{{ t.config.passengers.length }} 人</span>
              <span>间隔 {{ t.config.interval }}s</span>
              <span class="task-attempts">已查 {{ t.attempts }} 次</span>
            </div>
            <div v-if="t.matched_train" class="task-matched">命中：{{ t.matched_train }}</div>
            <div v-if="t.last_result" class="task-last">{{ t.last_result }}</div>
            <div class="task-bottom">
              <span class="task-time" v-if="t.last_query_time">上次查询 {{ t.last_query_time.split('T')[1] || t.last_query_time }}</span>
              <button v-if="['running','waiting','hb_waiting'].includes(t.status)" class="cancel-btn" @click="cancelTask(t.task_id)">取消</button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-overlay {
  min-height: calc(100vh - 56px);
  padding: 30px 24px;
  background:
    radial-gradient(ellipse at 30% 20%, rgba(123, 47, 255, 0.15) 0%, transparent 50%),
    #0a0e27;
}
.card { max-width: 820px; margin: 0 auto; position: relative; }
.close-btn {
  position: absolute; top: -8px; right: 0; background: none; border: none;
  color: var(--text-muted); font-size: 28px; cursor: pointer; font-family: inherit; line-height: 1;
}
.close-btn:hover { color: var(--text-primary); }
.title { font-size: 24px; font-weight: 700; margin-bottom: 4px; }
.sub { font-size: 13px; color: var(--text-muted); margin-bottom: 28px; }

.form-section, .tasks-section {
  background: rgba(255,255,255,0.03);
  border: 1px solid rgba(255,255,255,0.08);
  border-radius: 16px;
  padding: 24px;
  margin-bottom: 20px;
}
.form-title { font-size: 16px; font-weight: 700; margin-bottom: 18px; }

.row { display: flex; gap: 14px; margin-bottom: 14px; flex-wrap: wrap; }
.field { flex: 1; min-width: 140px; }
.field label { display: block; font-size: 12px; color: var(--text-secondary); margin-bottom: 6px; }
.field input, .field select {
  width: 100%; padding: 10px 12px; border-radius: 10px;
  border: 1px solid rgba(255,255,255,0.12); background: rgba(20,24,45,0.9);
  color: var(--text-primary); font-size: 14px; font-family: inherit; outline: none;
}
.field select { -webkit-appearance: none; appearance: none; cursor: pointer; }
.field select option {
  background: #151a33; color: #fff;
}
.field input:focus, .field select:focus { border-color: var(--neon-cyan); }
.search-btn-col { display: flex; align-items: flex-end; }
.query-btn {
  padding: 10px 20px; border-radius: 10px; border: none;
  background: linear-gradient(135deg, var(--neon-cyan), var(--neon-purple));
  color: #fff; font-size: 14px; font-weight: 600; cursor: pointer; font-family: inherit; white-space: nowrap;
}
.query-btn:disabled { opacity: 0.6; }

.hint { font-size: 13px; color: var(--text-muted); margin: 8px 0; }
.hint.ok { color: var(--neon-green); }

.block { margin-top: 18px; }
.block-label { font-size: 13px; color: var(--text-secondary); margin-bottom: 10px; font-weight: 600; }
.warn { color: var(--neon-orange); font-weight: 400; font-size: 12px; }

.train-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 8px; }
.train-chip {
  padding: 10px 12px; border-radius: 10px; cursor: pointer;
  border: 1px solid rgba(255,255,255,0.1); background: rgba(255,255,255,0.04);
  transition: all 0.2s; display: flex; flex-direction: column; gap: 2px;
}
.train-chip:hover { background: rgba(255,255,255,0.08); }
.train-chip.active { border-color: var(--neon-cyan); background: rgba(0,240,255,0.1); }
.tc-code { font-weight: 700; font-size: 15px; }
.tc-time { font-size: 11px; color: var(--text-muted); }

.seat-row { display: flex; flex-wrap: wrap; gap: 8px; }
.seat-chip {
  padding: 8px 14px; border-radius: 16px; cursor: pointer;
  border: 1px solid rgba(255,255,255,0.1); background: rgba(255,255,255,0.04);
  font-size: 13px; transition: all 0.2s;
}
.seat-chip:hover { background: rgba(255,255,255,0.08); }
.seat-chip.active {
  border-color: var(--neon-pink); background: rgba(255,45,149,0.12); color: var(--neon-pink);
}

.create-btn {
  width: 100%; padding: 14px; margin-top: 18px; border: none; border-radius: 14px;
  background: linear-gradient(135deg, var(--neon-pink), var(--neon-purple));
  color: #fff; font-size: 16px; font-weight: 700; cursor: pointer; font-family: inherit;
  letter-spacing: 2px; box-shadow: 0 4px 20px rgba(255,45,149,0.4);
}
.create-btn:hover:not(:disabled) { transform: translateY(-1px); }
.create-btn:disabled { opacity: 0.5; cursor: not-allowed; }

.live-hint { font-size: 12px; color: var(--neon-cyan); margin-bottom: 12px; animation: pulse 1.5s infinite; }
.empty { text-align: center; color: var(--text-muted); padding: 30px 0; font-size: 14px; }

.task-list { display: flex; flex-direction: column; gap: 10px; }
.task-card {
  padding: 14px 16px; border-radius: 12px;
  background: rgba(255,255,255,0.04); border: 1px solid rgba(255,255,255,0.06);
}
.task-top { display: flex; align-items: center; gap: 12px; margin-bottom: 8px; flex-wrap: wrap; }
.task-status { font-weight: 700; font-size: 14px; min-width: 56px; }
.task-route { font-size: 15px; font-weight: 600; }
.task-date { font-size: 12px; color: var(--text-muted); margin-left: auto; }
.task-mid { display: flex; gap: 14px; font-size: 12px; color: var(--text-secondary); flex-wrap: wrap; margin-bottom: 6px; }
.task-attempts { color: var(--neon-cyan); }
.task-matched { font-size: 13px; color: var(--neon-green); margin-bottom: 4px; }
.task-last { font-size: 12px; color: var(--text-muted); margin-bottom: 6px; }
.task-bottom { display: flex; justify-content: space-between; align-items: center; }
.task-time { font-size: 11px; color: var(--text-muted); }
.cancel-btn {
  padding: 5px 14px; border-radius: 12px; border: 1px solid var(--neon-red);
  background: transparent; color: var(--neon-red); font-size: 12px; cursor: pointer; font-family: inherit;
}
.cancel-btn:hover { background: var(--neon-red); color: #fff; }

@media (max-width: 600px) {
  .row { flex-direction: column; }
  .train-grid { grid-template-columns: repeat(auto-fill, minmax(110px, 1fr)); }
}
</style>
