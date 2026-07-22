<script setup>
import { computed, ref, watch } from 'vue'

const props = defineProps({
  count: { type: Number, default: 128 }
})

const displayCount = ref(props.count)
const isRolling = ref(false)

watch(() => props.count, (newVal, oldVal) => {
  if (newVal !== oldVal) {
    isRolling.value = true
    displayCount.value = newVal
    setTimeout(() => { isRolling.value = false }, 600)
  }
})

const colorClass = computed(() => {
  if (props.count > 100) return 'plenty'
  if (props.count > 30) return 'limited'
  return 'scarce'
})
</script>

<template>
  <div class="ticket-counter">
    <div class="counter-label">当前余票</div>
    <div class="counter-number" :class="[colorClass, { rolling: isRolling }]">
      <span class="number-value">{{ displayCount }}</span>
      <span class="number-unit">张</span>
    </div>
    <div class="counter-glow" :class="colorClass"></div>
  </div>
</template>

<style scoped>
.ticket-counter {
  position: relative;
  text-align: center;
  padding: 24px 0;
  flex: 1;
}

.counter-label {
  font-size: 16px;
  color: var(--text-secondary);
  letter-spacing: 6px;
  margin-bottom: 12px;
}

.counter-number {
  display: flex;
  align-items: baseline;
  justify-content: center;
  gap: 8px;
  position: relative;
  z-index: 2;
}

.number-value {
  font-family: 'Orbitron', monospace;
  font-size: 96px;
  font-weight: 900;
  line-height: 1;
  transition: color 0.5s ease;
}

.number-value.plenty {
  color: var(--neon-green);
  text-shadow: 0 0 20px rgba(0, 255, 136, 0.5), 0 0 60px rgba(0, 255, 136, 0.25);
  animation: glow-pulse 3s ease-in-out infinite;
}

.number-value.limited {
  color: var(--neon-orange);
  text-shadow: 0 0 20px rgba(255, 140, 0, 0.5), 0 0 60px rgba(255, 140, 0, 0.25);
  animation: glow-pulse 2s ease-in-out infinite;
}

.number-value.scarce {
  color: var(--neon-red);
  text-shadow: 0 0 20px rgba(255, 23, 68, 0.6), 0 0 60px rgba(255, 23, 68, 0.3);
  animation: glow-pulse 1s ease-in-out infinite;
}

.number-value.rolling {
  animation: count-roll 0.5s ease-out, glow-pulse 0.5s ease-in-out infinite;
}

.number-unit {
  font-size: 28px;
  color: var(--text-secondary);
  font-weight: 500;
}

.counter-glow {
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  width: 260px;
  height: 260px;
  border-radius: 50%;
  pointer-events: none;
  z-index: 0;
  opacity: 0.12;
  filter: blur(80px);
  transition: background 0.5s ease;
}

.counter-glow.plenty { background: var(--neon-green); }
.counter-glow.limited { background: var(--neon-orange); }
.counter-glow.scarce { background: var(--neon-red); }
</style>
