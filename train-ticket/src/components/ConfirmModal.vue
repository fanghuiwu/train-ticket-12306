<script setup>
import { ref, computed, watch } from 'vue'
import { orderAPI } from '../api/order'
import { train12306, loadPassengers } from '../stores/train12306'
import { isLoggedIn } from '../stores/auth'

const props = defineProps({
  visible: { type: Boolean, default: false },
  train: { type: Object, default: null },
  date: { type: String, default: '' },
})
const emit = defineEmits(['close', 'booked'])

// 席别选择
const selectedSeatType = ref('')

// 选座偏好（图片选座）：点击车厢布局图选座位位置，仅动车组可选
const seatPref = ref('')  // 选中的座位字母 '' / A / B / C / D / F
// 各席别车厢布局：左侧组 / 过道 / 右侧组；pos: win靠窗 aisle靠过道 mid中间
// 二等座3+2: A B C | D F；一等座2+2: A C | D F；商务座2+1: A C | F
const SEAT_LAYOUTS = {
  '二等座': { left: [{l:'A',p:'win',t:'窗'},{l:'B',p:'mid',t:'中'},{l:'C',p:'aisle',t:'过'}], right: [{l:'D',p:'aisle',t:'过'},{l:'F',p:'win',t:'窗'}] },
  '一等座': { left: [{l:'A',p:'win',t:'窗'},{l:'C',p:'aisle',t:'过'}], right: [{l:'D',p:'aisle',t:'过'},{l:'F',p:'win',t:'窗'}] },
  '商务座': { left: [{l:'A',p:'win',t:'窗'},{l:'C',p:'aisle',t:'过'}], right: [{l:'F',p:'win',t:'窗'}] },
  '特等座': { left: [{l:'A',p:'win',t:'窗'},{l:'C',p:'aisle',t:'过'}], right: [{l:'D',p:'aisle',t:'过'},{l:'F',p:'win',t:'窗'}] },
  '优选一等座': { left: [{l:'A',p:'win',t:'窗'},{l:'C',p:'aisle',t:'过'}], right: [{l:'D',p:'aisle',t:'过'},{l:'F',p:'win',t:'窗'}] },
}
const seatLayout = computed(() => SEAT_LAYOUTS[selectedSeatType.value] || null)
const seatPrefVisible = computed(() => !!seatLayout.value)
function pickSeat(letter) { seatPref.value = (seatPref.value === letter ? '' : letter) }
// 切换席别时，若新席别不支持选座则清空偏好
watch(seatPrefVisible, (v) => { if (!v) seatPref.value = '' })

// 乘客：手动填 或 从12306常用选
const useManual = ref(true)
const manualName = ref('')
const manualId = ref('')
const manualPhone = ref('')
const selectedPassengerIdx = ref(-1)

// 订票状态
const booking = ref(false)
const bookMsg = ref('')
const bookStep = ref(0) // 0~5
const bookSuccess = ref(false)

const seatOptions = computed(() => {
  if (!props.train) return []
  return (props.train.seats || []).filter((s) => s.state !== 'none')
})

watch(() => props.visible, async (v) => {
  if (v) {
    selectedSeatType.value = ''
    seatPref.value = ''
    manualName.value = ''
    manualId.value = ''
    manualPhone.value = ''
    selectedPassengerIdx.value = -1
    bookMsg.value = ''
    bookStep.value = 0
    bookSuccess.value = false
    booking.value = false
    useManual.value = !(train12306.loggedIn && train12306.passengers.length > 0)
    if (train12306.loggedIn) loadPassengers()
    // 默认选第一个有票席别
    if (seatOptions.value.length) selectedSeatType.value = seatOptions.value[0].seat_type
  }
})

function pickPassenger(idx) {
  selectedPassengerIdx.value = idx
  useManual.value = false
}

function selectSeat(name) {
  selectedSeatType.value = name
}

const stepLabels = ['本地预检', '提交订票', '初始化', '校验订单', '排队查询', '确认下单']

async function confirmBook() {
  if (!isLoggedIn()) {
    bookMsg.value = '请先登录系统账号'
    return
  }
  if (!selectedSeatType.value) {
    bookMsg.value = '请选择席别'
    return
  }
  // 乘客
  let passenger
  if (useManual.value) {
    if (!manualName.value || !manualId.value) {
      bookMsg.value = '请填写乘客姓名和证件号'
      return
    }
    passenger = {
      name: manualName.value,
      id_type: '身份证',
      id_type_code: '1',
      id_number: manualId.value,
      phone: manualPhone.value || '',
      passenger_type: '1',
      allEncStr: '',
    }
  } else {
    const p = train12306.passengers[selectedPassengerIdx.value]
    if (!p) { bookMsg.value = '请选择乘客'; return }
    passenger = {
      name: p.name,
      id_type: p.id_type || '身份证',
      id_type_code: p.id_type_code || '1',
      id_number: p.id_number,
      phone: p.phone || '',
      passenger_type: p.passenger_type || '1',
      allEncStr: p.allEncStr || '',
    }
  }

  if (!train12306.loggedIn) {
    bookMsg.value = '请先登录12306账号'
    return
  }

  booking.value = true
  bookMsg.value = ''
  bookSuccess.value = false

  // 模拟5步进度（后端是一次性返回，前端用渐进展示）
  const stepInterval = setInterval(() => {
    if (bookStep.value < 4 && booking.value) bookStep.value++
  }, 600)

  try {
    const bookData = {
      secret_str: props.train.secret_str,
      train_date: props.date,
      train_no: props.train.train_no,
      station_train_code: props.train.code,
      from_station: props.train.from,
      to_station: props.train.to,
      from_station_code: props.train.from_station_code,
      to_station_code: props.train.to_station_code,
      seat_type: selectedSeatType.value,
      passengers: [passenger],
      left_ticket: props.train.left_ticket,
      train_location: props.train.train_location,
      // 选座 wire 格式已由用户抽包确认：<排号><字母>（如选 C → "1C"）。单乘客传 "1"+字母。
      // 12306 无法满足时自动随机分配（不影响下单）。选座席别：二等座/一等座/商务座等动车组。
      choose_seats: seatPrefVisible.value && seatPref.value ? '1' + seatPref.value : '',
    }
    const res = await orderAPI.realBook(bookData)
    clearInterval(stepInterval)
    bookStep.value = res.step || 5
    bookMsg.value = res.message
    bookSuccess.value = res.success
    if (res.success) {
      emit('booked', res.order_data)
    }
  } catch (e) {
    clearInterval(stepInterval)
    bookMsg.value = e.response?.data?.detail || e.message || '订票失败'
  } finally {
    booking.value = false
  }
}
</script>

<template>
  <Teleport to="body">
    <Transition name="modal">
      <div v-if="visible" class="modal-overlay" @click.self="emit('close')">
        <div class="modal-dialog">
          <button class="modal-close" @click="emit('close')">&times;</button>
          <h3 class="modal-title">确认抢票</h3>

          <div v-if="train" class="modal-route">
            <span class="modal-station">{{ train.from }}</span>
            <span class="modal-arrow">→</span>
            <span class="modal-station">{{ train.to }}</span>
          </div>
          <div v-if="train" class="modal-train-info">
            <span class="modal-code">{{ train.code }}</span>
            <span>{{ train.depTime }} - {{ train.arrTime }}</span>
            <span>{{ date }}</span>
          </div>

          <!-- 席别选择 -->
          <div class="section-block">
            <div class="block-label">选择席别</div>
            <div class="seat-options">
              <div
                v-for="s in seatOptions" :key="s.seat_type"
                class="seat-opt"
                :class="{ active: selectedSeatType === s.seat_type, none: s.state === 'none' }"
                @click="s.state !== 'none' && selectSeat(s.seat_type)"
              >
                <span class="seat-opt-name">{{ s.seat_type }}</span>
                <span class="seat-opt-count" :class="s.state">{{ s.text }}</span>
                <span class="seat-opt-price" v-if="s.price">&yen;{{ s.price }}</span>
              </div>
            </div>
          </div>

          <!-- 图片选座（仅动车组可选座席别显示） -->
          <div v-if="seatPrefVisible" class="section-block">
            <div class="block-label">
              选座（点击车厢图选座位位置）
              <span class="block-hint">格式已确认（如选 C 传 1C），无法满足时系统自动分配</span>
            </div>
            <div class="seat-map">
              <div class="seat-carriage">
                <div class="carriage-head">车厢 · 行进方向 →</div>
                <div class="seat-row">
                  <div v-for="s in seatLayout.left" :key="s.l"
                       class="seat-box" :class="[s.p, { active: seatPref === s.l }]"
                       @click="pickSeat(s.l)">
                    <span class="seat-l">{{ s.l }}</span>
                    <span class="seat-t">{{ s.t }}</span>
                  </div>
                  <div class="seat-aisle">过道</div>
                  <div v-for="s in seatLayout.right" :key="s.l"
                       class="seat-box" :class="[s.p, { active: seatPref === s.l }]"
                       @click="pickSeat(s.l)">
                    <span class="seat-l">{{ s.l }}</span>
                    <span class="seat-t">{{ s.t }}</span>
                  </div>
                </div>
                <div v-if="seatPref" class="seat-picked">已选：{{ seatPref }} 座</div>
                <div v-else class="seat-picked muted">未选则系统自动分配</div>
              </div>
            </div>
          </div>

          <!-- 乘客 -->
          <div class="section-block">
            <div class="block-label">
              乘客信息
              <span v-if="train12306.loggedIn && train12306.passengers.length" class="block-hint">
                （已登录12306，可选择常用乘客）
              </span>
              <span v-else-if="!train12306.loggedIn" class="block-hint warn">
                （未登录12306，需先登录才能订票）
              </span>
            </div>

            <!-- 12306 常用乘客 -->
            <div v-if="train12306.loggedIn && train12306.passengers.length" class="passenger-picks">
              <div
                v-for="(p, i) in train12306.passengers" :key="i"
                class="passenger-pick"
                :class="{ active: selectedPassengerIdx === i && !useManual }"
                @click="pickPassenger(i)"
              >
                {{ p.name }}
              </div>
              <div class="passenger-pick" :class="{ active: useManual }" @click="useManual = true">+ 手动填写</div>
            </div>

            <!-- 手动填写 -->
            <div v-if="useManual || !train12306.passengers.length" class="manual-form">
              <input v-model="manualName" placeholder="乘客姓名" />
              <input v-model="manualId" placeholder="证件号码" />
              <input v-model="manualPhone" placeholder="手机号（选填）" />
            </div>
          </div>

          <!-- 订票进度 -->
          <div v-if="booking || bookMsg" class="book-status">
            <div v-if="booking" class="step-bar">
              <div
                v-for="(label, i) in stepLabels" :key="i"
                class="step-dot"
                :class="{ done: i < bookStep, current: i === bookStep }"
              >
                <span class="step-num">{{ i + 1 }}</span>
                <span class="step-label">{{ label }}</span>
              </div>
            </div>
            <p class="book-msg" :class="{ success: bookSuccess, fail: bookMsg && !bookSuccess }">
              {{ booking ? `${stepLabels[bookStep] || '处理中'}...` : bookMsg }}
            </p>
          </div>

          <div class="modal-actions">
            <button class="modal-cancel-btn" @click="emit('close')" :disabled="booking">
              {{ bookSuccess ? '关闭' : '取消' }}
            </button>
            <button
              class="modal-confirm-btn"
              :disabled="booking || bookSuccess"
              @click="confirmBook"
            >
              {{ booking ? '抢票中...' : (bookSuccess ? '抢票成功' : '确认抢票') }}
            </button>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.modal-overlay {
  position: fixed; inset: 0; background: rgba(0, 0, 0, 0.65);
  backdrop-filter: blur(6px); z-index: 1000;
  display: flex; align-items: center; justify-content: center; padding: 20px;
}
.modal-dialog {
  width: 100%; max-width: 480px;
  background: linear-gradient(160deg, #1a1f3a 0%, #0d1128 100%);
  border-radius: 20px; padding: 32px;
  border: 1px solid rgba(255, 255, 255, 0.1);
  box-shadow: 0 20px 60px rgba(0, 0, 0, 0.5);
  animation: scale-in 0.3s ease-out; position: relative;
  max-height: 90vh; overflow-y: auto;
}
.modal-close {
  position: absolute; top: 16px; right: 20px; background: none; border: none;
  color: var(--text-muted); font-size: 28px; cursor: pointer; font-family: inherit; line-height: 1;
}
.modal-close:hover { color: var(--text-primary); }
.modal-title { font-size: 20px; font-weight: 700; text-align: center; margin-bottom: 16px; }
.modal-route { display: flex; align-items: center; justify-content: center; gap: 20px; margin-bottom: 8px; }
.modal-station { font-size: 22px; font-weight: 700; }
.modal-arrow { color: var(--neon-purple); font-size: 20px; }
.modal-train-info { display: flex; gap: 14px; justify-content: center; font-size: 13px; color: var(--text-secondary); margin-bottom: 20px; }
.modal-code { color: var(--neon-cyan); font-weight: 600; }

.section-block { margin-bottom: 20px; }
.block-label { font-size: 13px; color: var(--text-secondary); margin-bottom: 10px; font-weight: 600; }
.block-hint { font-size: 12px; color: var(--text-muted); font-weight: 400; }
.block-hint.warn { color: var(--neon-orange); }

.seat-options { display: flex; flex-direction: column; gap: 8px; }
.seat-opt {
  display: flex; align-items: center; gap: 14px; padding: 12px 16px;
  background: rgba(255, 255, 255, 0.04); border-radius: 12px;
  border: 1px solid transparent; cursor: pointer; transition: all 0.2s;
}
.seat-opt:hover { background: rgba(255, 255, 255, 0.08); }
.seat-opt.active { border-color: var(--neon-cyan); background: rgba(0,240,255,0.08); }
.seat-opt.none { opacity: 0.4; cursor: not-allowed; }
.seat-opt-name { font-weight: 600; flex: 1; }
.seat-opt-count { font-size: 13px; }
.seat-opt-count.good { color: var(--neon-green); }
.seat-opt-count.warn { color: var(--neon-orange); }
.seat-opt-count.hot { color: var(--neon-red); }
.seat-opt-price { font-size: 15px; font-weight: 700; color: var(--neon-cyan); }

.passenger-picks { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }
.passenger-pick {
  padding: 8px 14px; border-radius: 16px; background: rgba(255,255,255,0.06);
  font-size: 13px; cursor: pointer; border: 1px solid transparent; transition: all 0.2s;
}
.passenger-pick:hover { background: rgba(255,255,255,0.1); }
.passenger-pick.active { border-color: var(--neon-cyan); background: rgba(0,240,255,0.1); color: var(--neon-cyan); }

.seat-map { display: flex; justify-content: center; }
.seat-carriage {
  width: 100%; max-width: 320px; padding: 14px; border-radius: 14px;
  background: rgba(255,255,255,0.03); border: 1px solid rgba(255,255,255,0.1);
}
.carriage-head { font-size: 11px; color: var(--text-muted); text-align: center; margin-bottom: 12px; letter-spacing: 1px; }
.seat-row { display: flex; align-items: stretch; justify-content: center; gap: 6px; }
.seat-box {
  width: 44px; height: 48px; border-radius: 8px 8px 4px 4px;
  background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.15);
  display: flex; flex-direction: column; align-items: center; justify-content: center;
  cursor: pointer; transition: all 0.15s;
}
.seat-box:hover { background: rgba(255,255,255,0.12); transform: translateY(-1px); }
.seat-box.win { border-color: rgba(0,240,255,0.35); }
.seat-box.aisle { border-color: rgba(123,47,255,0.35); }
.seat-box.active {
  background: linear-gradient(135deg, var(--neon-cyan), var(--neon-purple));
  border-color: transparent; color: #fff; transform: translateY(-2px);
  box-shadow: 0 4px 14px rgba(0,240,255,0.4);
}
.seat-l { font-size: 16px; font-weight: 700; }
.seat-t { font-size: 9px; color: var(--text-muted); }
.seat-box.active .seat-t { color: rgba(255,255,255,0.85); }
.seat-aisle { width: 26px; display: flex; align-items: center; justify-content: center; font-size: 9px; color: var(--text-muted); writing-mode: vertical-rl; }
.seat-picked { text-align: center; font-size: 12px; color: var(--neon-green); margin-top: 10px; }
.seat-picked.muted { color: var(--text-muted); }

.manual-form { display: flex; flex-direction: column; gap: 8px; }
.manual-form input {
  width: 100%; padding: 11px 14px; border-radius: 10px;
  border: 1px solid rgba(255,255,255,0.12); background: rgba(255,255,255,0.04);
  color: var(--text-primary); font-size: 14px; font-family: inherit; outline: none;
}
.manual-form input:focus { border-color: var(--neon-cyan); }

.book-status { margin: 18px 0; }
.step-bar { display: flex; gap: 4px; margin-bottom: 12px; }
.step-dot {
  flex: 1; display: flex; flex-direction: column; align-items: center; gap: 4px;
  opacity: 0.4; transition: opacity 0.3s;
}
.step-dot.done, .step-dot.current { opacity: 1; }
.step-num {
  width: 22px; height: 22px; border-radius: 50%; background: rgba(255,255,255,0.1);
  display: flex; align-items: center; justify-content: center; font-size: 11px;
}
.step-dot.done .step-num { background: var(--neon-green); }
.step-dot.current .step-num { background: var(--neon-cyan); animation: pulse 1s ease-in-out infinite; }
.step-label { font-size: 9px; color: var(--text-muted); text-align: center; }
.book-msg { text-align: center; font-size: 14px; color: var(--text-secondary); }
.book-msg.success { color: var(--neon-green); font-weight: 600; }
.book-msg.fail { color: var(--neon-red); }

.modal-actions { display: flex; gap: 12px; }
.modal-confirm-btn {
  flex: 1; padding: 14px; border: none; border-radius: 14px;
  background: linear-gradient(135deg, var(--neon-pink), var(--neon-purple));
  color: #fff; font-size: 16px; font-weight: 700; cursor: pointer; font-family: inherit;
  letter-spacing: 2px; box-shadow: 0 4px 20px rgba(255, 45, 149, 0.45); transition: transform 0.2s;
}
.modal-confirm-btn:hover:not(:disabled) { transform: translateY(-1px); }
.modal-confirm-btn:disabled { opacity: 0.6; cursor: not-allowed; }
.modal-cancel-btn {
  padding: 14px 24px; border: 1px solid rgba(255, 255, 255, 0.12); border-radius: 14px;
  background: transparent; color: var(--text-secondary); font-size: 15px; cursor: pointer;
  font-family: inherit; transition: border-color 0.2s;
}
.modal-cancel-btn:hover:not(:disabled) { border-color: rgba(255, 255, 255, 0.3); }
.modal-cancel-btn:disabled { opacity: 0.5; cursor: not-allowed; }

.modal-enter-active, .modal-leave-active { transition: opacity 0.3s ease; }
.modal-enter-from, .modal-leave-to { opacity: 0; }
</style>
