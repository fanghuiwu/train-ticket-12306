import axios from 'axios'
import { auth, logout } from '../stores/auth'

const API_BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000'

const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 60000,
  headers: { 'Content-Type': 'application/json' },
})

// 请求拦截器：自动注入 token
apiClient.interceptors.request.use((config) => {
  if (auth.token) {
    config.headers.Authorization = `Bearer ${auth.token}`
  }
  return config
})

// 响应拦截器：401 清登录态
apiClient.interceptors.response.use(
  (response) => response.data,
  (error) => {
    if (error.response?.status === 401) {
      // 订单/12306 相关接口 401 不强制登出系统账号（仅提示需要登录）
      const url = error.config?.url || ''
      if (!url.includes('/orders/') && !url.includes('/12306')) {
        logout()
      }
    }
    return Promise.reject(error)
  }
)

export default apiClient
