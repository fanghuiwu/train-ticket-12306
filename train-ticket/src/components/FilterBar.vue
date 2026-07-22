<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { generateDateOptions } from '../utils/format'
import { ticketAPI } from '../api/ticket'

const emit = defineEmits(['update:filters', 'search'])
const props = defineProps({
  filters: { type: Object, required: true },
})

const commonStations = ['北京', '上海', '广州', '深圳', '杭州', '成都', '武汉', '南京']
const dateOptions = generateDateOptions(15)

// 车站搜索：输入框 + 模糊匹配下拉
const fromInput = ref(props.filters.from || '')
const toInput = ref(props.filters.to || '')

// 父级外部更新 filters 时同步本地输入框
watch(() => props.filters.from, (v) => { if (fromInput.value !== v) fromInput.value = v || '' })
watch(() => props.filters.to, (v) => { if (toInput.value !== v) toInput.value = v || '' })
const fromDropdown = ref(false)
const toDropdown = ref(false)
const allStations = ref([])
const stationsLoaded = ref(false)

async function loadStations() {
  if (stationsLoaded.value) return
  try {
    const res = await ticketAPI.getStations()
    if (res.success) {
      allStations.value = res.data.map((s) => s.name)
      stationsLoaded.value = true
    }
  } catch (e) {
    // 拉取失败则仅用常用站
  }
}
onMounted(loadStations)

const fromMatches = computed(() => filterStations(fromInput.value))
const toMatches = computed(() => filterStations(toInput.value))

function filterStations(q) {
  if (!q) return []
  const list = stationsLoaded.value ? allStations.value : commonStations
  return list.filter((s) => s.includes(q)).slice(0, 8)
}

function pickFrom(name) {
  fromInput.value = name
  fromDropdown.value = false
  emit('update:filters', { ...props.filters, from: name })
}
function pickTo(name) {
  toInput.value = name
  toDropdown.value = false
  emit('update:filters', { ...props.filters, to: name })
}

function setFrom(v) { fromInput.value = v; emit('update:filters', { ...props.filters, from: v }) }
function setTo(v) { toInput.value = v; emit('update:filters', { ...props.filters, to: v }) }
function setDate(v) { emit('update:filters', { ...props.filters, date: v }) }

// 输入框失焦时同步值（允许输入任意站名）
function blurFrom() {
  setTimeout(() => { fromDropdown.value = false }, 150)
  if (fromInput.value) emit('update:filters', { ...props.filters, from: fromInput.value })
}
function blurTo() {
  setTimeout(() => { toDropdown.value = false }, 150)
  if (toInput.value) emit('update:filters', { ...props.filters, to: toInput.value })
}

function swap() {
  const f = props.filters.from
  const t = props.filters.to
  emit('update:filters', { ...props.filters, from: t, to: f })
  fromInput.value = t
  toInput.value = f
}

function doSearch() {
  emit('search')
}
</script>

<template>
  <div class="filter-bar">
    <!-- 出发 -->
    <div class="filter-row station-row">
      <span class="filter-label">出发</span>
      <div class="station-input-wrap">
        <input
          v-model="fromInput"
          class="station-input"
          placeholder="输入车站"
          @focus="loadStations(); fromDropdown = true"
          @blur="blurFrom"
        />
        <div class="capsule-list compact">
          <button
            v-for="s in commonStations" :key="'f'+s"
            class="capsule"
            :class="{ active: filters.from === s }"
            @click="setFrom(s)"
          >{{ s }}</button>
        </div>
        <div v-if="fromDropdown && fromMatches.length" class="dropdown">
          <div
            v-for="m in fromMatches" :key="m"
            class="dropdown-item"
            @mousedown.prevent="pickFrom(m)"
          >{{ m }}</div>
        </div>
      </div>
    </div>

    <button class="swap-btn" @click="swap" title="交换">⇄</button>

    <!-- 到达 -->
    <div class="filter-row station-row">
      <span class="filter-label">到达</span>
      <div class="station-input-wrap">
        <input
          v-model="toInput"
          class="station-input"
          placeholder="输入车站"
          @focus="loadStations(); toDropdown = true"
          @blur="blurTo"
        />
        <div class="capsule-list compact">
          <button
            v-for="s in commonStations" :key="'t'+s"
            class="capsule"
            :class="{ active: filters.to === s }"
            @click="setTo(s)"
          >{{ s }}</button>
        </div>
        <div v-if="toDropdown && toMatches.length" class="dropdown">
          <div
            v-for="m in toMatches" :key="m"
            class="dropdown-item"
            @mousedown.prevent="pickTo(m)"
          >{{ m }}</div>
        </div>
      </div>
    </div>

    <div class="filter-divider"></div>

    <!-- 日期 -->
    <div class="filter-row date-row">
      <span class="filter-label">日期</span>
      <div class="capsule-list date-list">
        <button
          v-for="d in dateOptions" :key="d.value"
          class="capsule"
          :class="{ active: filters.date === d.value }"
          @click="setDate(d.value)"
        >{{ d.label }}</button>
      </div>
    </div>

    <button class="search-btn" @click="doSearch">查询</button>
  </div>
</template>

<style scoped>
.filter-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 16px 24px;
  background: rgba(255, 255, 255, 0.02);
  border: 1px solid rgba(255, 255, 255, 0.06);
  border-radius: 16px;
  margin: 0 24px;
  flex-wrap: wrap;
}

.filter-row {
  display: flex;
  align-items: center;
  gap: 10px;
}

.station-row { flex: 1; min-width: 220px; }
.date-row { min-width: 320px; }

.filter-label {
  font-size: 13px;
  color: var(--text-muted);
  font-weight: 600;
  letter-spacing: 2px;
  flex-shrink: 0;
  min-width: 32px;
}

.station-input-wrap {
  position: relative;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.station-input {
  width: 100%;
  padding: 8px 14px;
  border-radius: 10px;
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: rgba(255, 255, 255, 0.04);
  color: var(--text-primary);
  font-size: 15px;
  font-family: inherit;
  outline: none;
  transition: border-color 0.2s;
}
.station-input:focus { border-color: var(--neon-cyan); }

.capsule-list {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.capsule-list.compact { flex-wrap: nowrap; overflow-x: auto; }
.capsule-list.date-list { max-width: 100%; overflow-x: auto; }

.capsule {
  flex-shrink: 0;
  padding: 7px 14px;
  border-radius: 18px;
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: rgba(255, 255, 255, 0.03);
  color: var(--text-secondary);
  font-size: 13px;
  cursor: pointer;
  transition: all 0.25s ease;
  white-space: nowrap;
  font-family: inherit;
  outline: none;
}
.capsule:hover {
  border-color: rgba(255, 255, 255, 0.25);
  background: rgba(255, 255, 255, 0.06);
}
.capsule:active { transform: scale(0.95); }
.capsule.active {
  background: linear-gradient(135deg, var(--neon-purple), var(--neon-pink));
  color: #fff;
  border-color: transparent;
  box-shadow: 0 4px 15px rgba(123, 47, 255, 0.4);
}

.dropdown {
  position: absolute;
  top: calc(100% + 4px);
  left: 0;
  right: 0;
  background: #151a33;
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 10px;
  z-index: 50;
  max-height: 240px;
  overflow-y: auto;
  box-shadow: 0 10px 30px rgba(0,0,0,0.4);
}
.dropdown-item {
  padding: 9px 14px;
  font-size: 14px;
  color: var(--text-secondary);
  cursor: pointer;
}
.dropdown-item:hover { background: rgba(255,255,255,0.06); color: var(--text-primary); }

.swap-btn {
  flex-shrink: 0;
  width: 36px;
  height: 36px;
  border-radius: 50%;
  border: 1px solid rgba(255,255,255,0.12);
  background: rgba(255,255,255,0.04);
  color: var(--text-secondary);
  font-size: 18px;
  cursor: pointer;
  transition: all 0.2s;
}
.swap-btn:hover { border-color: var(--neon-cyan); color: var(--neon-cyan); }

.filter-divider {
  width: 1px;
  height: 32px;
  background: rgba(255,255,255,0.08);
  flex-shrink: 0;
}

.search-btn {
  flex-shrink: 0;
  padding: 11px 28px;
  border-radius: 24px;
  border: none;
  background: linear-gradient(135deg, var(--neon-cyan), var(--neon-purple));
  color: #fff;
  font-size: 15px;
  font-weight: 700;
  cursor: pointer;
  font-family: inherit;
  letter-spacing: 2px;
  box-shadow: 0 4px 20px rgba(0, 240, 255, 0.35);
  transition: transform 0.2s;
}
.search-btn:hover { transform: translateY(-1px); }
.search-btn:active { transform: scale(0.96); }

@media (max-width: 768px) {
  .filter-bar { flex-direction: column; align-items: stretch; }
  .station-row, .date-row { min-width: 0; }
  .filter-divider { display: none; }
}
</style>
