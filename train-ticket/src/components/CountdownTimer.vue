<script setup>
import { ref, onMounted, onUnmounted, watch } from 'vue'

const props = defineProps({
  target: { type: String, default: '' },   // 开售时刻 ISO 字符串
  label: { type: String, default: '' },     // 车次标签，如 "G101 等 · 北京 · 01-15"
  expired: { type: Boolean, default: false }, // 父级强制标记已开售（任务已过开售点）
})

const days = ref(0)
const hours = ref(0)
const minutes = ref(0)
const seconds = ref(0)
const isUrgent = ref(false)
// 是否已开售：无 target 时为 true（占位态），倒计时归零或父级标记时也为 true
const expiredState = ref(true)

function updateCountdown() {
  if (!props.target) { expiredState.value = true; return }
  const now = Date.now()
  let diff = new Date(props.target).getTime() - now
  if (diff <= 0) { expiredState.value = true; return }
  expiredState.value = false

  days.value = Math.floor(diff / (1000 * 60 * 60 * 24))
  hours.value = Math.floor((diff % (1000 * 60 * 60 * 24)) / (1000 * 60 * 60))
  minutes.value = Math.floor((diff % (1000 * 60 * 60)) / (1000 * 60))
  seconds.value = Math.floor((diff % (1000 * 60)) / 1000)
  isUrgent.value = diff < 1000 * 60 * 10
}

let timer
onMounted(() => {
  updateCountdown()
  timer = setInterval(updateCountdown, 1000)
})
onUnmounted(() => clearInterval(timer))
watch(() => props.target, updateCountdown)

function pad(n) { return String(n).padStart(2, '0') }

const particles = Array.from({ length: 30 }, (_, i) => ({
  id: i,
  left: `${Math.random() * 100}%`,
  delay: `${Math.random() * 4}s`,
  duration: `${3 + Math.random() * 3}s`,
  size: `${2 + Math.random() * 4}px`,
}))
</script>

<template>
  <div class="countdown-wrapper">
    <div class="particles">
      <div
        v-for="p in particles" :key="p.id"
        class="particle"
        :style="{
          left: p.left,
          animationDelay: p.delay,
          animationDuration: p.duration,
          width: p.size,
          height: p.size,
        }"
      ></div>
    </div>

    <!-- 无 target：未登录或无 running 任务 -->
    <template v-if="!target">
      <div class="countdown-label">抢票倒计时</div>
      <div class="countdown-empty">暂无抢票任务</div>
    </template>

    <!-- 已开售：倒计时归零或任务已过开售点 -->
    <template v-else-if="expiredState || expired">
      <div class="countdown-label">开售中</div>
      <div class="countdown-empty live">已开售 · 抢票中</div>
      <div v-if="label" class="countdown-sub">{{ label }}</div>
    </template>

    <!-- 正常倒数 -->
    <template v-else>
      <div class="countdown-label">距离开售</div>
      <div class="countdown-digits" :class="{ urgent: isUrgent }">
        <div class="digit-block">
          <span class="digit">{{ pad(days) }}</span>
          <span class="digit-label">天</span>
        </div>
        <span class="digit-sep">:</span>
        <div class="digit-block">
          <span class="digit">{{ pad(hours) }}</span>
          <span class="digit-label">时</span>
        </div>
        <span class="digit-sep">:</span>
        <div class="digit-block">
          <span class="digit">{{ pad(minutes) }}</span>
          <span class="digit-label">分</span>
        </div>
        <span class="digit-sep">:</span>
        <div class="digit-block">
          <span class="digit">{{ pad(seconds) }}</span>
          <span class="digit-label">秒</span>
        </div>
      </div>
      <div v-if="label" class="countdown-sub">{{ label }}</div>
    </template>
  </div>
</template>

<style scoped>
.countdown-wrapper {
  position: relative;
  text-align: center;
  padding: 24px 40px;
  overflow: hidden;
  border-radius: 16px;
  background: rgba(255, 255, 255, 0.02);
  flex: 1;
  display: flex;
  flex-direction: column;
  justify-content: center;
}

.particles {
  position: absolute;
  inset: 0;
  pointer-events: none;
  overflow: hidden;
}

.particle {
  position: absolute;
  bottom: -10px;
  background: var(--neon-cyan);
  border-radius: 50%;
  opacity: 0;
  box-shadow: 0 0 6px var(--neon-cyan);
  animation: float-up linear infinite;
}

.countdown-label {
  font-size: 15px;
  color: var(--text-secondary);
  letter-spacing: 8px;
  margin-bottom: 16px;
  position: relative;
  z-index: 1;
}

.countdown-digits {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  position: relative;
  z-index: 1;
  animation: pulse 2s ease-in-out infinite;
}

.countdown-digits.urgent {
  animation: pulse 0.6s ease-in-out infinite;
}

.countdown-empty {
  font-family: 'Orbitron', monospace;
  font-size: 32px;
  font-weight: 700;
  color: var(--text-secondary);
  letter-spacing: 2px;
  position: relative;
  z-index: 1;
}
.countdown-empty.live {
  font-size: 26px;
  background: linear-gradient(135deg, var(--neon-green) 0%, var(--neon-cyan) 100%);
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
  background-clip: text;
  animation: shimmer 3s linear infinite, pulse 2s ease-in-out infinite;
}

.countdown-sub {
  font-size: 13px;
  color: var(--text-muted);
  margin-top: 14px;
  letter-spacing: 1px;
  position: relative;
  z-index: 1;
}

.digit-block {
  display: flex;
  flex-direction: column;
  align-items: center;
  min-width: 56px;
}

.digit {
  font-family: 'Orbitron', monospace;
  font-size: 48px;
  font-weight: 900;
  background: linear-gradient(135deg, var(--neon-pink) 0%, var(--neon-cyan) 50%, var(--neon-purple) 100%);
  background-size: 200% auto;
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
  background-clip: text;
  animation: shimmer 3s linear infinite;
  line-height: 1;
}

.digit-label {
  font-size: 12px;
  color: var(--text-muted);
  margin-top: 6px;
  letter-spacing: 2px;
}

.digit-sep {
  font-family: 'Orbitron', monospace;
  font-size: 36px;
  color: var(--text-muted);
  margin-top: -18px;
  background: linear-gradient(180deg, var(--neon-pink), var(--neon-cyan));
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
  background-clip: text;
  animation: shimmer 3s linear infinite;
}
</style>
