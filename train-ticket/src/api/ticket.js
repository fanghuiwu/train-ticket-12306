import apiClient from './client'

export const ticketAPI = {
  // 查询车票（无需登录）
  search: (fromStation, toStation, date) =>
    apiClient.get('/tickets/search', {
      params: { from_station: fromStation, to_station: toStation, date },
    }),
  // 获取车站列表
  getStations: () => apiClient.get('/tickets/stations'),
  // 查询车次经停站（无需登录）
  getRoute: (trainNo, fromCode, toCode, date) =>
    apiClient.get('/tickets/route', {
      params: { train_no: trainNo, from_station: fromCode, to_station: toCode, date },
    }),
}
