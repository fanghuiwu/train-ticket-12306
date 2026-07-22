<script setup>
import { ref } from 'vue'
import { authAPI } from '../api/auth'
import { setAuth } from '../stores/auth'

const emit = defineEmits(['success', 'close'])

const mode = ref('login') // login / register
const username = ref('')
const password = ref('')
const email = ref('')
const loading = ref(false)
const errorMsg = ref('')

async function submit() {
  if (!username.value || !password.value) {
    errorMsg.value = '请输入用户名和密码'
    return
  }
  if (mode.value === 'register' && password.value.length < 6) {
    errorMsg.value = '密码至少6位'
    return
  }
  loading.value = true
  errorMsg.value = ''
  try {
    if (mode.value === 'register') {
      await authAPI.register(username.value, password.value, email.value || undefined)
    }
    const res = await authAPI.login(username.value, password.value)
    setAuth(res.access_token, res.user)
    emit('success', res.user)
  } catch (e) {
    errorMsg.value = e.response?.data?.detail || e.message || '操作失败'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="page-overlay">
    <div class="auth-card">
      <button class="close-btn" @click="emit('close')">&times;</button>
      <div class="auth-tabs">
        <button :class="{ active: mode === 'login' }" @click="mode = 'login'">登录</button>
        <button :class="{ active: mode === 'register' }" @click="mode = 'register'">注册</button>
      </div>
      <h2 class="auth-title">{{ mode === 'login' ? '欢迎回来' : '创建账号' }}</h2>
      <p class="auth-sub">登录后可管理订单并进行真实抢票</p>

      <div class="form">
        <div class="field">
          <label>用户名</label>
          <input v-model="username" type="text" placeholder="至少3个字符" @keyup.enter="submit" />
        </div>
        <div class="field">
          <label>密码</label>
          <input v-model="password" type="password" placeholder="至少6位" @keyup.enter="submit" />
        </div>
        <div class="field" v-if="mode === 'register'">
          <label>邮箱（选填）</label>
          <input v-model="email" type="email" placeholder="example@mail.com" />
        </div>

        <p v-if="errorMsg" class="error">{{ errorMsg }}</p>

        <button class="submit-btn" :disabled="loading" @click="submit">
          {{ loading ? '处理中...' : (mode === 'login' ? '登 录' : '注 册') }}
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-overlay {
  min-height: calc(100vh - 56px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 40px 24px;
  background:
    radial-gradient(ellipse at 30% 20%, rgba(123, 47, 255, 0.2) 0%, transparent 50%),
    radial-gradient(ellipse at 70% 80%, rgba(0, 240, 255, 0.1) 0%, transparent 50%),
    #0a0e27;
}
.auth-card {
  width: 100%;
  max-width: 420px;
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid rgba(255, 255, 255, 0.1);
  border-radius: 20px;
  padding: 36px 32px;
  position: relative;
  backdrop-filter: blur(20px);
}
.close-btn {
  position: absolute; top: 16px; right: 20px; background: none; border: none;
  color: var(--text-muted); font-size: 28px; cursor: pointer; font-family: inherit; line-height: 1;
}
.close-btn:hover { color: var(--text-primary); }
.auth-tabs { display: flex; gap: 8px; margin-bottom: 24px; }
.auth-tabs button {
  flex: 1; padding: 10px; border-radius: 12px; border: 1px solid rgba(255,255,255,0.1);
  background: transparent; color: var(--text-secondary); font-size: 14px; cursor: pointer;
  font-family: inherit; transition: all 0.2s;
}
.auth-tabs button.active {
  background: linear-gradient(135deg, var(--neon-purple), var(--neon-pink));
  color: #fff; border-color: transparent;
}
.auth-title { font-size: 24px; font-weight: 700; margin-bottom: 6px; }
.auth-sub { font-size: 13px; color: var(--text-muted); margin-bottom: 28px; }
.field { margin-bottom: 18px; }
.field label { display: block; font-size: 13px; color: var(--text-secondary); margin-bottom: 8px; }
.field input {
  width: 100%; padding: 12px 14px; border-radius: 12px;
  border: 1px solid rgba(255,255,255,0.12); background: rgba(255,255,255,0.04);
  color: var(--text-primary); font-size: 15px; font-family: inherit; outline: none;
  transition: border-color 0.2s;
}
.field input:focus { border-color: var(--neon-cyan); }
.error {
  color: var(--neon-red); font-size: 13px; margin-bottom: 14px;
  padding: 10px 14px; background: rgba(255,23,68,0.1); border-radius: 10px;
}
.submit-btn {
  width: 100%; padding: 14px; border: none; border-radius: 14px;
  background: linear-gradient(135deg, var(--neon-pink), var(--neon-purple));
  color: #fff; font-size: 16px; font-weight: 700; cursor: pointer; font-family: inherit;
  letter-spacing: 2px; box-shadow: 0 4px 20px rgba(255, 45, 149, 0.4);
  transition: transform 0.2s;
}
.submit-btn:hover:not(:disabled) { transform: translateY(-1px); }
.submit-btn:disabled { opacity: 0.6; cursor: not-allowed; }
</style>
