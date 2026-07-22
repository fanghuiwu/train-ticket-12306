import apiClient from './client'

export const orderAPI = {
  // ── 订单管理 ──
  create: (orderData) => apiClient.post('/orders/create', orderData),
  list: (statusFilter) =>
    apiClient.get('/orders/list', {
      params: statusFilter ? { status_filter: statusFilter } : {},
    }),
  getDetail: (orderId) => apiClient.get(`/orders/${orderId}`),
  pay: (orderId) => apiClient.post(`/orders/${orderId}/pay`),
  cancel: (orderId) => apiClient.delete(`/orders/${orderId}`),

  // ── 12306 登录状态 ──
  check12306: () => apiClient.get('/orders/check-12306'),
  logout12306: () => apiClient.post('/orders/logout-12306'),

  // ── 扫码登录 ──
  get12306Qrcode: () => apiClient.get('/orders/qrcode'),
  check12306Qrcode: (uuid) =>
    apiClient.get('/orders/qrcode/check', { params: { uuid } }),

  // ── 密码登录 ──
  startPasswordLogin: (username, password) =>
    apiClient.post('/orders/login/password/start', { username, password }),
  sendSmsCode: (username, idLast4) =>
    apiClient.post('/orders/login/password/send-sms', {
      username, id_last4: idLast4,
    }),
  smsLogin: (username, password, smsCode) =>
    apiClient.post('/orders/login/password/sms-login', {
      username, password, sms_code: smsCode,
    }),

  // ── Cookie 注入 ──
  set12306Cookies: (cookieStr) =>
    apiClient.post('/orders/set-12306-cookies', {}, {
      headers: { 'X-12306-Cookies': cookieStr },
    }),

  // ── 乘客 / 订票 ──
  get12306Passengers: () => apiClient.get('/orders/12306-passengers'),
  // real-book 含异步出票轮询，可能耗时数十秒，单独放宽超时到 120s
  realBook: (bookData) => apiClient.post('/orders/real-book', bookData, { timeout: 120000 }),
}
