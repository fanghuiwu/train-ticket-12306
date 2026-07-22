import apiClient from './client'

export const authAPI = {
  register: (username, password, email) =>
    apiClient.post('/auth/register', { username, password, email }),
  login: (username, password) =>
    apiClient.post('/auth/login', { username, password }),
  logout: () => apiClient.post('/auth/logout'),
}
