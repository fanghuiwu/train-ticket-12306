<script setup>
import { ref, onMounted, onUnmounted } from 'vue'
import { orderAPI } from '../api/order'
import { train12306, check12306Status, loadPassengers, set12306LoggedIn, logout12306 } from '../stores/train12306'

const emit = defineEmits(['done', 'close'])

const tab = ref('qrcode') // qrcode / password / cookie
const statusMsg = ref('')
const errorMsg = ref('')
const loading = ref(false)

onMounted(() => {
  check12306Status().then(() => {
    if (train12306.loggedIn) loadPassengers()
  })
})

// ── 扫码登录 ──
const qrImage = ref('')
const qrUuid = ref('')
let pollTimer = null

async function getQrcode() {
  errorMsg.value = ''
  loading.value = true
  try {
    const res = await orderAPI.get12306Qrcode()
    if (res.success) {
      qrImage.value = 'data:image/png;base64,' + res.image
      qrUuid.value = res.uuid
      startPolling()
    } else {
      errorMsg.value = res.message || '获取二维码失败'
    }
  } catch (e) {
    errorMsg.value = e.response?.data?.detail || e.message
  } finally {
    loading.value = false
  }
}

function startPolling() {
  stopPolling()
  pollTimer = setInterval(async () => {
    if (!qrUuid.value) return stopPolling()
    try {
      const res = await orderAPI.check12306Qrcode(qrUuid.value)
      const code = res.code
      if (code === '0') statusMsg.value = '等待扫码...'
      else if (code === '1') statusMsg.value = '已扫描，请在手机确认'
      else if (code === '2') {
        statusMsg.value = '登录成功！'
        stopPolling()
        set12306LoggedIn(true)
        await loadPassengers()
      } else if (code === '3') {
        statusMsg.value = '二维码已过期，请刷新'
        stopPolling()
      }
    } catch (e) { /* 忽略单次失败 */ }
  }, 2000)
}

function stopPolling() {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
}

onUnmounted(stopPolling)

// ── 密码登录 ──
const pwUsername = ref('')
const pwPassword = ref('')
const needSms = ref(false)
const idLast4 = ref('')
const smsCode = ref('')

async function passwordStart() {
  errorMsg.value = ''
  if (!pwUsername.value || !pwPassword.value) {
    errorMsg.value = '请输入用户名和密码'
    return
  }
  loading.value = true
  try {
    const res = await orderAPI.startPasswordLogin(pwUsername.value, pwPassword.value)
    if (!res.success) {
      errorMsg.value = res.message
      loading.value = false
      return
    }
    if (res.step === 'done') {
      statusMsg.value = '登录成功！'
      set12306LoggedIn(true)
      await loadPassengers()
    } else if (res.step === 'sms_verify') {
      needSms.value = true
      statusMsg.value = '需要短信验证，请填写证件号后4位'
    }
  } catch (e) {
    errorMsg.value = e.response?.data?.detail || e.message
  } finally {
    loading.value = false
  }
}

async function sendSms() {
  errorMsg.value = ''
  if (idLast4.value.length !== 4) {
    errorMsg.value = '请输入4位证件号后4位'
    return
  }
  loading.value = true
  try {
    const res = await orderAPI.sendSmsCode(pwUsername.value, idLast4.value)
    if (res.success) statusMsg.value = '验证码已发送至绑定手机'
    else errorMsg.value = res.message
  } catch (e) {
    errorMsg.value = e.response?.data?.detail || e.message
  } finally {
    loading.value = false
  }
}

async function smsLogin() {
  errorMsg.value = ''
  if (!smsCode.value) { errorMsg.value = '请输入验证码'; return }
  loading.value = true
  try {
    const res = await orderAPI.smsLogin(pwUsername.value, pwPassword.value, smsCode.value)
    if (res.success) {
      statusMsg.value = '登录成功！'
      set12306LoggedIn(true)
      await loadPassengers()
    } else errorMsg.value = res.message
  } catch (e) {
    errorMsg.value = e.response?.data?.detail || e.message
  } finally {
    loading.value = false
  }
}

// ── Cookie 注入 ──
const cookieStr = ref('')

async function setCookies() {
  errorMsg.value = ''
  if (!cookieStr.value.trim()) { errorMsg.value = '请粘贴 Cookie'; return }
  loading.value = true
  try {
    const res = await orderAPI.set12306Cookies(cookieStr.value)
    if (res.success) {
      statusMsg.value = 'Cookie 有效，已登录12306'
      set12306LoggedIn(true)
      await loadPassengers()
    } else errorMsg.value = res.message || 'Cookie 无效或已过期'
  } catch (e) {
    errorMsg.value = e.response?.data?.detail || e.message
  } finally {
    loading.value = false
  }
}

function finish() {
  emit('done')
}

async function doLogout12306() {
  loading.value = true
  try {
    await logout12306()
    statusMsg.value = ''
    errorMsg.value = ''
    qrImage.value = ''
    qrUuid.value = ''
    stopPolling()
    tab.value = 'qrcode'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="page-overlay">
    <div class="card">
      <button class="close-btn" @click="emit('close')">&times;</button>
      <h2 class="title">12306 账号登录</h2>
      <p class="sub">登录真实12306账号后才能进行真实订票</p>

      <!-- 状态条 -->
      <div class="status-bar" :class="{ ok: train12306.loggedIn }">
        <span class="status-dot" :class="{ on: train12306.loggedIn }"></span>
        {{ train12306.loggedIn ? '已登录12306' : (train12306.checking ? '检查中...' : '未登录12306') }}
      </div>

      <div v-if="train12306.loggedIn" class="success-box">
        <p>✅ 12306 账号已登录，常用乘客 {{ train12306.passengers.length }} 人</p>
        <div v-if="train12306.passengers.length" class="passenger-list">
          <div v-for="(p, i) in train12306.passengers" :key="i" class="passenger-chip">
            {{ p.name }} · {{ p.id_type }}
          </div>
        </div>
        <button class="primary-btn" @click="finish">返回抢票</button>
        <button class="secondary-btn" :disabled="loading" @click="doLogout12306">
          {{ loading ? '退出中...' : '退出登录 · 重新登录' }}
        </button>
      </div>

      <template v-else>
        <div class="tabs">
          <button :class="{ active: tab === 'qrcode' }" @click="tab = 'qrcode'">扫码登录</button>
          <button :class="{ active: tab === 'password' }" @click="tab = 'password'">密码登录</button>
          <button :class="{ active: tab === 'cookie' }" @click="tab = 'cookie'">Cookie</button>
        </div>

        <!-- 扫码 -->
        <div v-if="tab === 'qrcode'" class="tab-content">
          <div class="qr-area">
            <img v-if="qrImage" :src="qrImage" class="qr-img" alt="二维码" />
            <div v-else class="qr-placeholder">
              <span>点击下方按钮获取二维码</span>
            </div>
          </div>
          <p v-if="statusMsg" class="status-text">{{ statusMsg }}</p>
          <button class="primary-btn" :disabled="loading" @click="getQrcode">
            {{ loading ? '获取中...' : (qrImage ? '刷新二维码' : '获取二维码') }}
          </button>
          <p class="tip">用12306 APP扫描二维码，确认后自动登录</p>
        </div>

        <!-- 密码 -->
        <div v-if="tab === 'password'" class="tab-content">
          <div class="field">
            <label>12306 用户名</label>
            <input v-model="pwUsername" type="text" placeholder="12306账号用户名" />
          </div>
          <div class="field">
            <label>密码</label>
            <input v-model="pwPassword" type="password" placeholder="12306密码" />
          </div>
          <template v-if="needSms">
            <div class="field row">
              <input v-model="idLast4" type="text" placeholder="证件号后4位" maxlength="4" />
              <button class="mini-btn" :disabled="loading" @click="sendSms">发送验证码</button>
            </div>
            <div class="field">
              <input v-model="smsCode" type="text" placeholder="短信验证码" />
            </div>
            <button class="primary-btn" :disabled="loading" @click="smsLogin">
              {{ loading ? '处理中...' : '验证并登录' }}
            </button>
          </template>
          <button v-else class="primary-btn" :disabled="loading" @click="passwordStart">
            {{ loading ? '处理中...' : '登录' }}
          </button>
          <p v-if="statusMsg" class="status-text">{{ statusMsg }}</p>
        </div>

        <!-- Cookie -->
        <div v-if="tab === 'cookie'" class="tab-content">
          <div class="field">
            <label>12306 Cookie</label>
            <textarea v-model="cookieStr" rows="5" placeholder="在浏览器登录12306后，复制 Cookie 粘贴到这里&#10;格式: name1=value1; name2=value2; ..."></textarea>
          </div>
          <button class="primary-btn" :disabled="loading" @click="setCookies">
            {{ loading ? '验证中...' : '设置 Cookie' }}
          </button>
          <p class="tip">F12 → Network → 任意请求 → Headers → Cookie，整段复制</p>
        </div>

        <p v-if="errorMsg" class="error">{{ errorMsg }}</p>
      </template>
    </div>
  </div>
</template>

<style scoped>
.page-overlay {
  min-height: calc(100vh - 56px);
  display: flex; align-items: center; justify-content: center;
  padding: 40px 24px;
  background:
    radial-gradient(ellipse at 30% 20%, rgba(123, 47, 255, 0.2) 0%, transparent 50%),
    radial-gradient(ellipse at 70% 80%, rgba(0, 240, 255, 0.1) 0%, transparent 50%),
    #0a0e27;
}
.card {
  width: 100%; max-width: 460px;
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid rgba(255, 255, 255, 0.1);
  border-radius: 20px; padding: 36px 32px; position: relative;
  backdrop-filter: blur(20px);
}
.close-btn {
  position: absolute; top: 16px; right: 20px; background: none; border: none;
  color: var(--text-muted); font-size: 28px; cursor: pointer; font-family: inherit; line-height: 1;
}
.close-btn:hover { color: var(--text-primary); }
.title { font-size: 24px; font-weight: 700; margin-bottom: 6px; }
.sub { font-size: 13px; color: var(--text-muted); margin-bottom: 24px; }
.status-bar {
  display: flex; align-items: center; gap: 10px;
  padding: 12px 16px; border-radius: 12px;
  background: rgba(255,255,255,0.04); font-size: 14px; margin-bottom: 20px;
}
.status-bar.ok { background: rgba(0,255,136,0.1); color: var(--neon-green); }
.status-dot { width: 10px; height: 10px; border-radius: 50%; background: var(--text-muted); }
.status-dot.on { background: var(--neon-green); box-shadow: 0 0 10px var(--neon-green); }

.success-box { text-align: center; }
.success-box p { font-size: 15px; color: var(--neon-green); margin-bottom: 16px; }
.passenger-list { display: flex; flex-wrap: wrap; gap: 8px; justify-content: center; margin-bottom: 20px; }
.passenger-chip {
  padding: 6px 12px; border-radius: 16px; background: rgba(255,255,255,0.06);
  font-size: 13px; color: var(--text-secondary);
}

.tabs { display: flex; gap: 8px; margin-bottom: 24px; }
.tabs button {
  flex: 1; padding: 10px; border-radius: 12px; border: 1px solid rgba(255,255,255,0.1);
  background: transparent; color: var(--text-secondary); font-size: 14px; cursor: pointer;
  font-family: inherit; transition: all 0.2s;
}
.tabs button.active {
  background: linear-gradient(135deg, var(--neon-cyan), var(--neon-purple));
  color: #fff; border-color: transparent;
}

.tab-content { display: flex; flex-direction: column; align-items: center; }
.qr-area { margin-bottom: 16px; }
.qr-img { width: 200px; height: 200px; border-radius: 12px; background: #fff; padding: 8px; }
.qr-placeholder {
  width: 200px; height: 200px; border-radius: 12px;
  border: 2px dashed rgba(255,255,255,0.15);
  display: flex; align-items: center; justify-content: center;
  color: var(--text-muted); font-size: 13px; text-align: center; padding: 20px;
}
.status-text { font-size: 14px; color: var(--neon-cyan); margin: 12px 0; }

.field { width: 100%; margin-bottom: 16px; }
.field label { display: block; font-size: 13px; color: var(--text-secondary); margin-bottom: 8px; }
.field input, .field textarea {
  width: 100%; padding: 12px 14px; border-radius: 12px;
  border: 1px solid rgba(255,255,255,0.12); background: rgba(255,255,255,0.04);
  color: var(--text-primary); font-size: 14px; font-family: inherit; outline: none;
  transition: border-color 0.2s; resize: vertical;
}
.field input:focus, .field textarea:focus { border-color: var(--neon-cyan); }
.field.row { display: flex; gap: 8px; }
.field.row input { flex: 1; }
.mini-btn {
  padding: 0 16px; border-radius: 12px; border: 1px solid var(--neon-cyan);
  background: transparent; color: var(--neon-cyan); font-size: 13px; cursor: pointer; font-family: inherit;
}
.mini-btn:disabled { opacity: 0.5; }

.primary-btn {
  width: 100%; padding: 14px; border: none; border-radius: 14px;
  background: linear-gradient(135deg, var(--neon-pink), var(--neon-purple));
  color: #fff; font-size: 16px; font-weight: 700; cursor: pointer; font-family: inherit;
  letter-spacing: 2px; box-shadow: 0 4px 20px rgba(255, 45, 149, 0.4);
  transition: transform 0.2s; margin-top: 4px;
}
.primary-btn:hover:not(:disabled) { transform: translateY(-1px); }
.primary-btn:disabled { opacity: 0.6; cursor: not-allowed; }
.secondary-btn {
  width: 100%; padding: 12px; border: 1px solid rgba(255,255,255,0.2); border-radius: 14px;
  background: rgba(255,255,255,0.04); color: var(--text-secondary); font-size: 14px;
  cursor: pointer; font-family: inherit; margin-top: 10px; transition: all 0.2s;
}
.secondary-btn:hover:not(:disabled) { border-color: var(--neon-red); color: var(--neon-red); }
.secondary-btn:disabled { opacity: 0.5; cursor: not-allowed; }
.tip { font-size: 12px; color: var(--text-muted); margin-top: 14px; text-align: center; line-height: 1.6; }
.error {
  color: var(--neon-red); font-size: 13px; margin-top: 14px;
  padding: 10px 14px; background: rgba(255,23,68,0.1); border-radius: 10px; width: 100%;
}
</style>
