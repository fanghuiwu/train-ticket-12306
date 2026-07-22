import apiClient from './client'

export const ticketAPI = {
  // 查询车票（无需登录）
  search: (fromStation, toStation, date) =>
    apiClient.get('/tickets/search', {
      params: { from_station: fromStation, to_station: toStation, date },
    }),
  // 获取车站列表
  getStations: () => apiClient.get('/tickets/stations'),
}
