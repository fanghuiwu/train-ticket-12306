import { reactive } from 'vue'
import { orderAPI } from '../api/order'
import { isLoggedIn } from './auth'

// 12306 登录状态与常用乘客（跨组件共享）
export const train12306 = reactive({
  loggedIn: false,        // 是否已登录12306
  checking: false,
  passengers: [],         // 常用乘客
  passengersLoaded: false,
})

export async function check12306Status() {
  if (!isLoggedIn()) {
    train12306.loggedIn = false
    return false
  }
  train12306.checking = true
  try {
    const res = await orderAPI.check12306()
    train12306.loggedIn = !!res.success
    return train12306.loggedIn
  } catch (e) {
    train12306.loggedIn = false
    return false
  } finally {
    train12306.checking = false
  }
}

export async function loadPassengers() {
  if (!train12306.loggedIn || train12306.passengersLoaded) return train12306.passengers
  try {
    const res = await orderAPI.get12306Passengers()
    if (res.success) {
      train12306.passengers = res.data
      train12306.passengersLoaded = true
    }
    return train12306.passengers
  } catch (e) {
    return []
  }
}

export function set12306LoggedIn(v) {
  train12306.loggedIn = v
  if (!v) {
    train12306.passengers = []
    train12306.passengersLoaded = false
  }
}

export async function logout12306() {
  try {
    await orderAPI.logout12306()
  } catch (e) {
    // 即使后端调用失败也清前端状态
  }
  set12306LoggedIn(false)
}
