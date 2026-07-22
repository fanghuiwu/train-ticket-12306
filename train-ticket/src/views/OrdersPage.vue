<script setup>
import { ref, onMounted } from 'vue'
import { orderAPI } from '../api/order'

const emit = defineEmits(['close'])

const orders = ref([])
const loading = ref(false)
const errorMsg = ref('')

const statusMap = {
  pending: { text: '待支付', color: 'var(--neon-orange)' },
  paid: { text: '已支付', color: 'var(--neon-green)' },
  booked: { text: '已出票', color: 'var(--neon-green)' },
  cancelled: { text: '已取消', color: 'var(--text-muted)' },
  queuing: { text: '排队中', color: 'var(--neon-cyan)' },
  failed: { text: '失败', color: 'var(--neon-red)' },
}

async function loadOrders() {
  loading.value = true
  errorMsg.value = ''
  try {
    const res = await orderAPI.list()
    if (res.success) orders.value = res.data
    else errorMsg.value = res.message
  } catch (e) {
    errorMsg.value = e.response?.data?.detail || e.message
  } finally {
    loading.value = false
  }
}

async function pay(order) {
  try {
    const res = await orderAPI.pay(order.id)
    if (res.success) { Object.assign(order, res.data) }
    else alert(res.message)
  } catch (e) { alert(e.response?.data?.detail || e.message) }
}

async function cancel(order) {
  if (!confirm('确定取消该订单？')) return
  try {
    const res = await orderAPI.cancel(order.id)
    if (res.success) Object.assign(order, res.data)
    else alert(res.message)
  } catch (e) { alert(e.response?.data?.detail || e.message) }
}

onMounted(loadOrders)
</script>

<template>
  <div class="page-overlay">
    <div class="card">
      <button class="close-btn" @click="emit('close')">&times;</button>
      <div class="header">
        <h2 class="title">我的订单</h2>
        <button class="refresh-btn" @click="loadOrders" :disabled="loading">刷新</button>
      </div>

      <div v-if="loading" class="empty">加载中...</div>
      <div v-else-if="errorMsg" class="empty error">{{ errorMsg }}</div>
      <div v-else-if="orders.length === 0" class="empty">
        <p>暂无订单</p>
        <p class="sub">抢票成功后会在这里显示</p>
      </div>

      <div v-else class="order-list">
        <div v-for="o in orders" :key="o.id" class="order-item">
          <div class="order-top">
            <div class="order-route">
              <span>{{ o.from_station }}</span>
              <span class="arrow">→</span>
              <span>{{ o.to_station }}</span>
            </div>
            <span class="order-status" :style="{ color: (statusMap[o.status] || {}).color }">
              {{ (statusMap[o.status] || {}).text || o.status }}
            </span>
          </div>
          <div class="order-mid">
            <span class="train-no">{{ o.train_no }}</span>
            <span>{{ o.departure_date }}</span>
            <span>{{ o.seat_type }}</span>
          </div>
          <div class="order-bottom">
            <div class="passenger">
              👤 {{ o.passenger?.name }} · {{ o.passenger?.phone || '—' }}
            </div>
            <div class="order-actions">
              <button v-if="o.status === 'pending'" class="action-btn pay" @click="pay(o)">支付</button>
              <button v-if="o.status === 'pending'" class="action-btn cancel" @click="cancel(o)">取消</button>
            </div>
          </div>
          <div class="order-no">订单号：{{ o.order_no }}</div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-overlay {
  min-height: calc(100vh - 56px);
  padding: 40px 24px;
  background:
    radial-gradient(ellipse at 30% 20%, rgba(123, 47, 255, 0.15) 0%, transparent 50%),
    #0a0e27;
}
.card {
  max-width: 720px; margin: 0 auto;
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid rgba(255, 255, 255, 0.1);
  border-radius: 20px; padding: 32px; position: relative;
  backdrop-filter: blur(20px);
}
.close-btn {
  position: absolute; top: 16px; right: 20px; background: none; border: none;
  color: var(--text-muted); font-size: 28px; cursor: pointer; font-family: inherit; line-height: 1;
}
.close-btn:hover { color: var(--text-primary); }
.header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 24px; }
.title { font-size: 22px; font-weight: 700; }
.refresh-btn {
  padding: 6px 16px; border-radius: 14px; border: 1px solid rgba(255,255,255,0.15);
  background: rgba(255,255,255,0.04); color: var(--text-primary); font-size: 13px; cursor: pointer; font-family: inherit;
}
.refresh-btn:hover { border-color: var(--neon-cyan); color: var(--neon-cyan); }
.empty { text-align: center; padding: 60px 0; color: var(--text-muted); }
.empty .sub { font-size: 13px; margin-top: 8px; }
.empty.error { color: var(--neon-red); }

.order-list { display: flex; flex-direction: column; gap: 12px; }
.order-item {
  padding: 18px 20px; border-radius: 14px;
  background: rgba(255,255,255,0.04); border: 1px solid rgba(255,255,255,0.06);
}
.order-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.order-route { font-size: 18px; font-weight: 700; }
.order-route .arrow { color: var(--neon-purple); margin: 0 8px; }
.order-status { font-size: 14px; font-weight: 600; }
.order-mid { display: flex; gap: 16px; font-size: 13px; color: var(--text-secondary); margin-bottom: 12px; }
.order-mid .train-no { color: var(--neon-cyan); font-weight: 600; }
.order-bottom { display: flex; justify-content: space-between; align-items: center; }
.passenger { font-size: 13px; color: var(--text-secondary); }
.order-actions { display: flex; gap: 8px; }
.action-btn {
  padding: 6px 16px; border-radius: 14px; border: 1px solid rgba(255,255,255,0.15);
  background: transparent; font-size: 13px; cursor: pointer; font-family: inherit; transition: all 0.2s;
}
.action-btn.pay { border-color: var(--neon-green); color: var(--neon-green); }
.action-btn.pay:hover { background: var(--neon-green); color: #0a0e27; }
.action-btn.cancel { border-color: var(--neon-red); color: var(--neon-red); }
.action-btn.cancel:hover { background: var(--neon-red); color: #fff; }
.order-no { font-size: 11px; color: var(--text-muted); margin-top: 10px; }
</style>
