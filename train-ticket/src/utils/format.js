// 日期与余票格式化工具

// 生成未来 N 天的日期选项
export function generateDateOptions(days = 15) {
  const options = []
  const weekdayMap = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']
  const today = new Date()
  today.setHours(0, 0, 0, 0)

  for (let i = 0; i < days; i++) {
    const d = new Date(today)
    d.setDate(d.getDate() + i)
    const yyyy = d.getFullYear()
    const mm = String(d.getMonth() + 1).padStart(2, '0')
    const dd = String(d.getDate()).padStart(2, '0')
    const value = `${yyyy}-${mm}-${dd}` // 后端格式
    const labelParts = []
    if (i === 0) labelParts.push('今天')
    else if (i === 1) labelParts.push('明天')
    else if (i === 2) labelParts.push('后天')
    else labelParts.push(weekdayMap[d.getDay()])
    options.push({
      value,
      label: `${mm}-${dd} ${labelParts.join('')}`,
    })
  }
  return options
}

// 今日日期 YYYY-MM-DD
export function todayISO() {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

// 抢票开售规则：发车日期往前推 14 天，当日 10:00 开售（所有车次固定早上 10:00 开售）
const SALE_LEAD_DAYS = 14
const SALE_HOUR = 10

// 计算某抢票任务的开售时刻。返回 { time: Date, isPast: bool } 或 null（数据不全）
export function computeSaleTime(config) {
  if (!config?.date) return null
  const [y, m, d] = config.date.split('-').map(Number)
  if (!y || !m || !d) return null
  const saleAt = new Date(y, m - 1, d, SALE_HOUR, 0, 0, 0)
  saleAt.setDate(saleAt.getDate() - SALE_LEAD_DAYS)
  return { time: saleAt, isPast: saleAt.getTime() <= Date.now() }
}

// 余票显示文本与状态
// available_count 可能是: 数字 / "有" / "无" / "无票" / "--"
export function seatDisplay(available) {
  if (available === null || available === undefined || available === '' || available === '--') {
    return { text: '—', state: 'none', numeric: 0 }
  }
  if (typeof available === 'number') {
    if (available === 0) return { text: '无', state: 'none', numeric: 0 }
    if (available <= 5) return { text: `${available}张`, state: 'hot', numeric: available }
    if (available <= 20) return { text: `${available}张`, state: 'warn', numeric: available }
    return { text: `${available}张`, state: 'good', numeric: available }
  }
  const s = String(available)
  if (s === '有' || s === '有票') return { text: '有票', state: 'good', numeric: 20 }
  if (s === '无' || s === '无票' || s === '0') return { text: '无', state: 'none', numeric: 0 }
  if (/^\d+$/.test(s)) {
    const n = parseInt(s, 10)
    if (n === 0) return { text: '无', state: 'none', numeric: 0 }
    if (n <= 5) return { text: `${n}张`, state: 'hot', numeric: n }
    if (n <= 20) return { text: `${n}张`, state: 'warn', numeric: n }
    return { text: `${n}张`, state: 'good', numeric: n }
  }
  return { text: s, state: 'warn', numeric: 0 }
}

// 把后端 TicketResponse 转成前端展示结构
export function normalizeTicket(t) {
  const tr = t.train
  const seats = (t.seats || []).map((s) => ({
    seat_type: s.seat_type,
    available_count: s.available_count,
    price: s.price,
    ...seatDisplay(s.available_count),
  }))
  return {
    id: `${tr.train_no}-${tr.departure_time}-${tr.to_station}`,
    code: tr.train_code,
    train_no: tr.train_no,
    type: trainType(tr.train_code),
    from: tr.from_station,
    to: tr.to_station,
    depTime: tr.departure_time,
    arrTime: tr.arrival_time,
    duration: tr.duration,
    seats,
    // 下单必需字段
    secret_str: t.secret_str,
    left_ticket: t.left_ticket,
    from_station_code: t.from_station_code,
    to_station_code: t.to_station_code,
    train_location: t.train_location,
  }
}

export function trainType(code) {
  if (!code) return ''
  const c = code[0].toUpperCase()
  if (c === 'G') return '高铁'
  if (c === 'D') return '动车'
  if (c === 'C') return '城际'
  if (c === 'Z') return '直达'
  if (c === 'T') return '特快'
  if (c === 'K') return '快速'
  return '其他'
}

// 统计总余票：仅累加确切的数字余票，定性值（"有票"/"无"）不计入，避免虚增
export function totalAvailable(tickets) {
  let sum = 0
  for (const t of tickets) {
    for (const s of t.seats) {
      if (typeof s.available_count === 'number') {
        sum += s.available_count
      } else if (typeof s.available_count === 'string' && /^\d+$/.test(s.available_count)) {
        sum += parseInt(s.available_count, 10)
      }
    }
  }
  return sum
}
