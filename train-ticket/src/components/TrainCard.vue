<script setup>
import { ref, computed } from 'vue'
import { ticketAPI } from '../api/ticket'

const props = defineProps({
  train: { type: Object, required: true },
  date: { type: String, default: '' },
})
const emit = defineEmits(['grab', 'reselect'])

// seats 已在 normalizeTicket 中预处理，含 text/state/numeric
const seats = computed(() => props.train.seats || [])

// 经停站：点击卡片展开，懒加载一次后缓存
const expanded = ref(false)
const stations = ref(null) // null=未加载，[]=已加载（可能为空）
const loadingStations = ref(false)
const stationsMsg = ref('')

async function toggleRoute() {
  expanded.value = !expanded.value
  if (expanded.value && stations.value === null && !loadingStations.value) {
    loadingStations.value = true
    stationsMsg.value = ''
    try {
      const res = await ticketAPI.getRoute(
        props.train.train_no,
        props.train.from_station_code,
        props.train.to_station_code,
        props.date,
      )
      if (res.success && res.data) {
        stations.value = res.data
        if (!stations.value.length) stationsMsg.value = '未查询到经停站信息'
      } else {
        stations.value = []
        stationsMsg.value = res.message || '经停站查询失败'
      }
    } catch (e) {
      stations.value = []
      stationsMsg.value = e.response?.data?.detail || e.message
    } finally {
      loadingStations.value = false
    }
  }
}

// 本段乘车的上/下车站高亮
function isFrom(s) { return s.station_name === props.train.from }
function isTo(s) { return s.station_name === props.train.to }

// 出发站在经停列表中的位置；其之前的站已驶过，不能作为到达站
const fromIdx = computed(() => (stations.value || []).findIndex(isFrom))

function canSelect(s, idx) {
  if (isTo(s)) return false          // 当前到达站无需重选
  if (fromIdx.value === -1) return true  // 匹配不到出发站时不限制
  return idx > fromIdx.value
}

// 到达站重选：先弹框确认，再通知父组件以新到达站重新查询
const pendingStation = ref(null)

function askReselect(s) {
  pendingStation.value = s
}

function confirmReselect() {
  const s = pendingStation.value
  pendingStation.value = null
  if (s) emit('reselect', s.station_name)
}

function maxOf(seats) {
  return Math.max(20, ...seats.map((s) => s.numeric || 0))
}

function percent(s) {
  const m = maxOf(seats.value)
  return Math.min((s.numeric / m) * 100, 100)
}

const seatColors = {
  '商务座': '#ff2d95',
  '一等座': '#00f0ff',
  '二等座': '#7b2fff',
  '特等座': '#ff8c00',
  '硬卧': '#00ff88',
  '软卧': '#ff2d95',
  '硬座': '#00f0ff',
  '软座': '#7b2fff',
  '无座': '#ff1744',
  '动卧': '#ff8c00',
  '优选一等座': '#00f0ff',
  '软卧/动卧一等卧': '#ff2d95',
}
function colorOf(seatType) {
  return seatColors[seatType] || '#00f0ff'
}
</script>

<template>
  <div class="train-card" @click="toggleRoute">
    <div class="card-main">
      <!-- Left: Train info & route -->
      <div class="card-left">
        <div class="train-info">
          <span class="train-code">{{ train.code }}</span>
          <span class="train-type">{{ train.type }}</span>
          <span class="expand-hint" :class="{ open: expanded }">经停站</span>
        </div>
        <div class="route-info">
          <div class="station-time">
            <span class="time">{{ train.depTime }}</span>
            <span class="station">{{ train.from }}</span>
          </div>
          <div class="duration-line">
            <span class="duration-text">{{ train.duration }}</span>
            <div class="line-track">
              <span class="dot start"></span>
              <span class="line"></span>
              <span class="dot end"></span>
            </div>
          </div>
          <div class="station-time end">
            <span class="time">{{ train.arrTime }}</span>
            <span class="station">{{ train.to }}</span>
          </div>
        </div>
      </div>

      <!-- Middle: Seat availability (动态) -->
      <div class="card-seats">
        <div v-for="(s, i) in seats" :key="i" class="seat-row">
          <span class="seat-name">{{ s.seat_type }}</span>
          <div class="seat-bar-wrap">
            <div class="seat-bar">
              <div
                class="seat-bar-fill"
                :style="{ width: percent(s) + '%', background: colorOf(s.seat_type) }"
              ></div>
            </div>
            <span class="seat-count" :class="s.state">{{ s.text }}</span>
          </div>
          <span class="seat-price" v-if="s.price">&yen;{{ s.price }}</span>
        </div>
      </div>

      <!-- Right: Action -->
      <div class="card-action">
        <button class="grab-btn" @click.stop="emit('grab', train)">
          <span>立即抢票</span>
          <span class="grab-ripple"></span>
        </button>
      </div>
    </div>

    <!-- 经停站面板（点击卡片展开） -->
    <div v-if="expanded" class="route-panel" @click.stop>
      <div class="route-header">
        <span>{{ train.code }} 经停站</span>
        <span class="route-count">共 {{ (stations || []).length }} 站</span>
      </div>

      <div v-if="loadingStations" class="route-loading">
        <div class="mini-spinner"></div>
        <span>正在查询经停站...</span>
      </div>
      <div v-else-if="stationsMsg" class="route-msg">{{ stationsMsg }}</div>

      <div v-else class="station-list">
        <div class="station-row head">
          <span class="st-no"></span>
          <span class="st-arr">到达</span>
          <span class="st-dep">发车</span>
          <span class="st-rail-col"></span>
          <span class="st-name">车站</span>
          <span class="st-stop">停留</span>
        </div>
        <div
          v-for="(s, i) in stations" :key="s.station_no"
          class="station-row"
          :class="{ from: isFrom(s), to: isTo(s), selectable: canSelect(s, i) }"
          @click.stop="canSelect(s, i) && askReselect(s)"
        >
          <span class="st-no">{{ s.station_no }}</span>
          <span class="st-arr">{{ s.arrive_time === '----' ? '--:--' : s.arrive_time }}</span>
          <span class="st-dep">{{ s.start_time === '----' ? '--:--' : s.start_time }}</span>
          <div class="st-rail">
            <span class="seg" :class="{ hide: s.station_no === 1 }"></span>
            <span class="st-dot"></span>
            <span class="seg" :class="{ hide: s.station_no === stations.length }"></span>
          </div>
          <span class="st-name">{{ s.station_name }}</span>
          <span class="st-stop">
            {{ s.stopover_time === '----' ? (s.station_no === 1 ? '始发' : '终到') : s.stopover_time }}
          </span>
          <span class="st-select-tag">到这站</span>
        </div>
      </div>
    </div>

    <!-- 到达站重选确认弹框 -->
    <Teleport to="body">
      <div v-if="pendingStation" class="modal-overlay" @click.self="pendingStation = null">
        <div class="modal-dialog reselect-dialog">
          <h3 class="modal-title">更改到达站</h3>
          <div class="rm-route">
            <span class="rm-station">{{ train.from }}</span>
            <span class="rm-arrow">&rarr;</span>
            <span class="rm-station target">{{ pendingStation.station_name }}</span>
          </div>
          <p class="rm-desc">
            {{ train.code }} 将于 {{ pendingStation.arrive_time === '----' ? '--:--' : pendingStation.arrive_time }}
            到达 {{ pendingStation.station_name }}。<br />
            确认以 {{ train.from }} -> {{ pendingStation.station_name }} 重新查询所有车次？
          </p>
          <div class="rm-actions">
            <button class="rm-btn cancel" @click="pendingStation = null">取消</button>
            <button class="rm-btn ok" @click="confirmReselect">确认查询</button>
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.train-card {
  display: flex;
  flex-direction: column;
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 16px;
  padding: 20px 24px;
  margin-bottom: 12px;
  backdrop-filter: blur(20px);
  transition: border-color 0.3s, transform 0.2s;
  cursor: pointer;
}
.train-card:hover {
  border-color: rgba(255, 255, 255, 0.18);
  transform: translateY(-1px);
}
.card-main { display: flex; align-items: center; gap: 24px; }
.card-left { flex-shrink: 0; min-width: 220px; }
.train-info { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; }
.train-code { font-size: 22px; font-weight: 700; letter-spacing: 1px; }
.train-type {
  font-size: 12px; padding: 3px 8px; border-radius: 4px;
  background: rgba(123, 47, 255, 0.2); color: var(--neon-purple);
}
.expand-hint {
  margin-left: auto; font-size: 11px; color: var(--text-muted);
  display: inline-flex; align-items: center; gap: 3px; transition: color 0.2s;
}
.expand-hint::after { content: '▾'; transition: transform 0.25s; }
.expand-hint.open { color: var(--neon-cyan); }
.expand-hint.open::after { transform: rotate(180deg); }
.train-card:hover .expand-hint { color: var(--neon-cyan); }
.route-info { display: flex; align-items: center; justify-content: space-between; }
.station-time { text-align: center; min-width: 56px; }
.station-time .time { display: block; font-size: 22px; font-weight: 700; font-family: 'Orbitron', monospace; }
.station-time .station { display: block; font-size: 12px; color: var(--text-muted); margin-top: 2px; }
.station-time.end .time { font-size: 18px; font-weight: 500; color: var(--text-secondary); }
.duration-line { flex: 1; text-align: center; padding: 0 14px; }
.duration-text { font-size: 11px; color: var(--text-muted); display: block; margin-bottom: 6px; }
.line-track { display: flex; align-items: center; }
.dot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }
.dot.start { background: var(--neon-cyan); box-shadow: 0 0 8px var(--neon-cyan); }
.dot.end { background: var(--neon-pink); box-shadow: 0 0 8px var(--neon-pink); }
.line { flex: 1; height: 1px; background: linear-gradient(90deg, var(--neon-cyan), var(--neon-pink)); }
.card-seats { flex: 1; border-left: 1px solid rgba(255, 255, 255, 0.08); padding-left: 24px; }
.seat-row { display: flex; align-items: center; gap: 10px; margin-bottom: 7px; }
.seat-row:last-child { margin-bottom: 0; }
.seat-name { font-size: 12px; color: var(--text-secondary); min-width: 84px; }
.seat-bar-wrap { flex: 1; display: flex; align-items: center; gap: 8px; }
.seat-bar { flex: 1; height: 6px; border-radius: 3px; background: rgba(255, 255, 255, 0.08); overflow: hidden; }
.seat-bar-fill { height: 100%; border-radius: 3px; transition: width 0.6s ease; position: relative; }
.seat-bar-fill::after {
  content: ''; position: absolute; right: 0; top: 0; width: 3px; height: 100%;
  background: #fff; border-radius: 2px; opacity: 0.6;
}
.seat-count { font-size: 12px; font-weight: 600; min-width: 44px; text-align: right; }
.seat-count.good { color: var(--neon-green); }
.seat-count.warn { color: var(--neon-orange); }
.seat-count.hot { color: var(--neon-red); }
.seat-count.none { color: var(--text-muted); }
.seat-price { font-size: 13px; font-weight: 600; color: var(--neon-cyan); min-width: 52px; text-align: right; }
.card-action { flex-shrink: 0; border-left: 1px solid rgba(255, 255, 255, 0.08); padding-left: 20px; }
.grab-btn {
  padding: 12px 28px; border: none; border-radius: 24px;
  background: linear-gradient(135deg, var(--neon-pink), var(--neon-purple));
  color: #fff; font-size: 15px; font-weight: 600; cursor: pointer;
  font-family: inherit; letter-spacing: 1px;
  box-shadow: 0 4px 20px rgba(255, 45, 149, 0.4);
  transition: transform 0.2s, box-shadow 0.2s; overflow: hidden; position: relative;
}
.grab-btn:hover { transform: translateY(-2px); box-shadow: 0 8px 30px rgba(255, 45, 149, 0.55); }
.grab-btn:active { transform: scale(0.95); }
.grab-ripple { position: absolute; inset: 0; border-radius: 24px; background: rgba(255, 255, 255, 0.2); opacity: 0; }
.grab-btn:active .grab-ripple { animation: ripple 0.6s ease-out; }

/* ===== 经停站面板 ===== */
.route-panel {
  margin-top: 16px;
  background: rgba(10, 14, 39, 0.5);
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 12px;
  padding: 12px 12px 8px;
}
.route-header {
  display: flex; justify-content: space-between; align-items: center;
  font-size: 14px; font-weight: 700; color: var(--text-primary); margin-bottom: 8px;
  padding: 0 6px;
}
.route-count { font-size: 12px; font-weight: 400; color: var(--text-secondary); }
.route-loading {
  display: flex; align-items: center; gap: 10px;
  padding: 10px 0; font-size: 13px; color: var(--text-secondary);
}
.mini-spinner {
  width: 16px; height: 16px; flex-shrink: 0;
  border: 2px solid rgba(255, 255, 255, 0.1);
  border-top-color: var(--neon-cyan);
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }
.route-msg { padding: 6px 0; font-size: 13px; color: var(--text-secondary); }

.station-list {
  max-height: 320px; overflow-y: auto; padding-right: 4px;
}
.station-list::-webkit-scrollbar { width: 4px; }
.station-list::-webkit-scrollbar-thumb { background: rgba(255, 255, 255, 0.15); border-radius: 2px; }
.station-row {
  display: flex; align-items: center; gap: 10px;
  padding: 7px 6px; border-radius: 6px;
}
.station-row:not(.head):nth-child(even) { background: rgba(255, 255, 255, 0.03); }
.station-row.head {
  padding: 4px 6px 8px; margin-bottom: 2px;
  font-size: 11px; font-weight: 400; color: var(--text-muted); letter-spacing: 1px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.12);
}
.st-no {
  width: 18px; text-align: right; font-size: 11px; color: var(--text-muted);
  font-family: 'Orbitron', monospace; flex-shrink: 0;
}
.st-arr, .st-dep {
  width: 54px; text-align: right; font-size: 13px; font-weight: 700;
  color: var(--text-secondary); font-family: 'Orbitron', monospace;
  white-space: nowrap; flex-shrink: 0;
}
.st-rail-col { width: 14px; flex-shrink: 0; }
.st-rail {
  display: flex; flex-direction: column; align-items: center;
  width: 14px; align-self: stretch; flex-shrink: 0;
}
.st-rail .seg { width: 1px; flex: 1; background: rgba(255, 255, 255, 0.15); }
.st-rail .seg.hide { background: transparent; }
.st-dot {
  width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0;
  background: rgba(255, 255, 255, 0.45);
}
.st-name { flex: 1; font-size: 14px; font-weight: 600; color: var(--text-primary); }
.st-stop { min-width: 46px; text-align: right; font-size: 12px; color: var(--text-secondary); flex-shrink: 0; }

.station-row.from .st-dot { background: var(--neon-cyan); box-shadow: 0 0 8px var(--neon-cyan); }
.station-row.from .st-name { color: var(--neon-cyan); font-weight: 700; }
.station-row.to .st-dot { background: var(--neon-pink); box-shadow: 0 0 8px var(--neon-pink); }
.station-row.to .st-name { color: var(--neon-pink); font-weight: 700; }

/* 可选为新到达站的站点行 */
.station-row.selectable { cursor: pointer; position: relative; }
.station-list .station-row.selectable:hover { background: rgba(0, 240, 255, 0.08); }
.station-row.selectable:hover .st-name { color: var(--neon-cyan); }
.station-row.selectable:hover .st-dot { background: var(--neon-cyan); box-shadow: 0 0 8px var(--neon-cyan); }
.st-select-tag {
  position: absolute; right: 6px; top: 50%; transform: translateY(-50%);
  font-size: 11px; color: var(--neon-cyan); white-space: nowrap;
  padding: 2px 9px; border-radius: 10px;
  background: #10142e; border: 1px solid rgba(0, 240, 255, 0.45);
  opacity: 0; transition: opacity 0.15s; pointer-events: none;
}
.station-row.selectable:hover .st-select-tag { opacity: 1; }

/* ===== 到达站重选确认弹框 ===== */
.modal-overlay {
  position: fixed; inset: 0; background: rgba(0, 0, 0, 0.65);
  backdrop-filter: blur(6px); z-index: 1000;
  display: flex; align-items: center; justify-content: center; padding: 20px;
}
.modal-dialog {
  width: 100%; max-width: 420px;
  background: linear-gradient(160deg, #1a1f3a 0%, #0d1128 100%);
  border-radius: 20px; padding: 28px 32px;
  border: 1px solid rgba(255, 255, 255, 0.1);
  box-shadow: 0 20px 60px rgba(0, 0, 0, 0.5);
  animation: scale-in 0.3s ease-out;
}
.modal-title { font-size: 20px; font-weight: 700; text-align: center; margin-bottom: 16px; }
.rm-route {
  display: flex; align-items: center; justify-content: center; gap: 16px;
  margin-bottom: 14px;
}
.rm-station { font-size: 22px; font-weight: 700; }
.rm-station.target { color: var(--neon-cyan); text-shadow: 0 0 12px rgba(0, 240, 255, 0.5); }
.rm-arrow { color: var(--neon-purple); font-size: 20px; }
.rm-desc {
  font-size: 13px; color: var(--text-secondary); text-align: center;
  line-height: 1.8; margin-bottom: 22px;
}
.rm-actions { display: flex; gap: 12px; }
.rm-btn {
  flex: 1; padding: 11px 0; border-radius: 12px;
  font-size: 14px; font-weight: 600; cursor: pointer; font-family: inherit;
  transition: all 0.2s;
}
.rm-btn.cancel {
  background: rgba(255, 255, 255, 0.06); color: var(--text-secondary);
  border: 1px solid rgba(255, 255, 255, 0.1);
}
.rm-btn.cancel:hover { background: rgba(255, 255, 255, 0.12); color: var(--text-primary); }
.rm-btn.ok {
  border: none;
  background: linear-gradient(135deg, var(--neon-cyan), var(--neon-purple));
  color: #fff; box-shadow: 0 4px 16px rgba(0, 240, 255, 0.3);
}
.rm-btn.ok:hover { transform: translateY(-1px); box-shadow: 0 6px 22px rgba(0, 240, 255, 0.45); }

@media (max-width: 768px) {
  .card-main { flex-direction: column; align-items: stretch; gap: 16px; }
  .card-left { min-width: 0; }
  .card-seats { border-left: none; border-top: 1px solid rgba(255,255,255,0.08); padding-left: 0; padding-top: 14px; }
  .card-action { border-left: none; padding-left: 0; display: flex; justify-content: center; }
}
</style>
