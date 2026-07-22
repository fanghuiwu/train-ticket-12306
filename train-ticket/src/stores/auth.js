import { reactive } from 'vue'

const TOKEN_KEY = 'eee_ticket_token'
const USER_KEY = 'eee_ticket_user'

function loadUser() {
  try {
    return JSON.parse(localStorage.getItem(USER_KEY) || 'null')
  } catch (e) {
    return null
  }
}

// 轻量认证状态（不引入 Pinia，用 reactive）
export const auth = reactive({
  token: localStorage.getItem(TOKEN_KEY) || '',
  user: loadUser(),
})

export function setAuth(token, user) {
  auth.token = token
  auth.user = user
  if (token) {
    localStorage.setItem(TOKEN_KEY, token)
  } else {
    localStorage.removeItem(TOKEN_KEY)
  }
  if (user) {
    localStorage.setItem(USER_KEY, JSON.stringify(user))
  } else {
    localStorage.removeItem(USER_KEY)
  }
}

export function logout() {
  setAuth('', null)
}

export function isLoggedIn() {
  return !!auth.token
}
