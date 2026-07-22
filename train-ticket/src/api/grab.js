import apiClient from './client'

export const grabAPI = {
  create: (config) => apiClient.post('/grab/create', config),
  list: () => apiClient.get('/grab/list'),
  getDetail: (taskId) => apiClient.get(`/grab/${taskId}`),
  cancel: (taskId) => apiClient.post(`/grab/${taskId}/cancel`),
}
