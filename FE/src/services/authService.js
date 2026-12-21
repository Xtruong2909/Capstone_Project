import apiClient from './apiClient'

let restoringSession

export const authService = {
  async forgotPassword(email) {
    const response = await apiClient.post('/auth/forgot-password', { email })
    return response.data
  },
  async verifyOtp(email, otp) {
    const response = await apiClient.post('/auth/verify-otp', { email, otp })
    return response.data
  },
  async resetPassword(email, resetToken, newPassword) {
    const response = await apiClient.post('/auth/reset-password', {
      email, reset_token: resetToken, new_password: newPassword,
    })
    return response.data
  },
  /**
   * Đăng nhập người dùng
   * @param {{ email: string, password: string }} credentials 
   * @returns {Promise<{ csrf_token: string, user: object }>}
   */
  async login(credentials) {
    try {
      const response = await apiClient.post('/auth/session/login', credentials)
      return response.data
    } catch (error) {
      if (error.response?.status !== 403 || error.response.data?.detail !== 'Invalid CSRF token') {
        throw error
      }
    }

    // Another tab may have rotated the cookie while this tab kept the old nonce.
    const currentSession = await authService.restoreSession().catch((error) => {
      if (error.response?.status !== 401) throw error
      return null
    })
    const config = currentSession?.csrf_token
      ? { headers: { 'X-CSRF-Token': currentSession.csrf_token } }
      : undefined
    const response = await apiClient.post('/auth/session/login', credentials, config)
    return response.data
  },

  async logout() {
    const response = await apiClient.post('/auth/session/logout', undefined, { timeout: 10000 })
    return response.data
  },

  async changeInitialPassword(newPassword) {
    const response = await apiClient.post('/auth/session/change-password', { new_password: newPassword })
    return response.data
  },

  /**
   * Lấy thông tin tài khoản hiện tại từ Token (GET /api/v1/auth/me)
   * @returns {Promise<object>}
   */
  async getCurrentUser() {
    const response = await apiClient.get('/auth/me')
    return response.data
  },

  restoreSession() {
    if (!restoringSession) {
      restoringSession = apiClient.get('/auth/session', { timeout: 10000 })
        .then((response) => response.data)
        .finally(() => { restoringSession = null })
    }
    return restoringSession
  },

  /**
   * Đổi mật khẩu trong Profile bằng mật khẩu hiện tại (POST /api/v1/auth/profile/change-password)
   * @param {{ current_password: string, new_password: string, confirm_new_password: string }} payload
   * @returns {Promise<{ message: string }>}
   */
  async changePasswordInProfile(payload) {
    const response = await apiClient.post('/auth/profile/change-password', payload)
    return response.data
  },
}
