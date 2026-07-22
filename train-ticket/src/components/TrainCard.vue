<script setup>
import { computed } from 'vue'

const props = defineProps({
  train: { type: Object, required: true },
})
const emit = defineEmits(['grab'])

// seats 已在 normalizeTicket 中预处理，含 text/state/numeric
const seats = computed(() => props.train.seats || [])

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
  <div class="train-card">
    <!-- Left: Train info & route -->
    <div class="card-left">
      <div class="train-info">
        <span class="train-code">{{ train.code }}</span>
        <span class="train-type">{{ train.type }}</span>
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
      <button class="grab-btn" @click="emit('grab', train)">
        <span>立即抢票</span>
        <span class="grab-ripple"></span>
      </button>
    </div>
  </div>
</template>

<style scoped>
.train-card {
  display: flex;
  align-items: center;
  gap: 24px;
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 16px;
  padding: 20px 24px;
  margin-bottom: 12px;
  backdrop-filter: blur(20px);
  transition: border-color 0.3s, transform 0.2s;
}
.train-card:hover {
  border-color: rgba(255, 255, 255, 0.18);
  transform: translateY(-1px);
}
.card-left { flex-shrink: 0; min-width: 220px; }
.train-info { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; }
.train-code { font-size: 22px; font-weight: 700; letter-spacing: 1px; }
.train-type {
  font-size: 12px; padding: 3px 8px; border-radius: 4px;
  background: rgba(123, 47, 255, 0.2); color: var(--neon-purple);
}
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

@media (max-width: 768px) {
  .train-card { flex-direction: column; align-items: stretch; gap: 16px; }
  .card-left { min-width: 0; }
  .card-seats { border-left: none; border-top: 1px solid rgba(255,255,255,0.08); padding-left: 0; padding-top: 14px; }
  .card-action { border-left: none; padding-left: 0; display: flex; justify-content: center; }
}
</style>
