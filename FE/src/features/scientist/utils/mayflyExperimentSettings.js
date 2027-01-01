export const STAGES = [
  ['ha', 'Historical Average'],
  ['arima', 'ARIMA'],
  ['forecast', 'Dự báo trên Test'],
  ['evaluation', 'Đánh giá và so sánh'],
]

export const METRICS = {
  mae: 'MAE', rmse: 'RMSE', mape: 'MAPE (%)', mse: 'MSE', r2: 'R²', wape: 'WAPE (%)',
  train_seconds: 'Thời gian huấn luyện (s)', predict_seconds: 'Thời gian dự báo (s)',
}

export const EVALUATION_METRICS = ['mae', 'rmse', 'r2', 'train_seconds', 'predict_seconds']

export const FOREST_NAMES = { A1: 'RF_30s', A2: 'RF_5min', A3: 'RF_15min' }

export const ARIMA_FIELDS = [
  ['p', 'Bậc tự hồi quy', 'Số nguyên ≥ 0', 'Bài báo §6.1 theo độ phân giải'],
  ['d', 'Bậc sai phân', 'Số nguyên ≥ 0', 'Bài báo §6.1: d = 1'],
  ['q', 'Bậc trung bình trượt', 'Số nguyên ≥ 0', 'Bài báo §6.1 theo độ phân giải'],
  ['resolution', 'Độ phân giải', '30 giây hoặc 5 phút', 'Bài báo §6.1'],
  ['history_hours', 'Lịch sử dùng để fit, tính từ cuối Train', 'Số giờ > 0, không vượt Train', 'Đề xuất triển khai'],
  ['trend', 'Xu hướng', 'Không, hằng, tuyến tính hoặc cả hai; tương thích d', 'Mặc định statsmodels khi d > 0: không xu hướng'],
  ['transform', 'Biến đổi Volume trước khi fit', 'Căn bậc hai hoặc giữ nguyên', 'Bài báo §6.1: căn bậc hai'],
  ['strategy', 'Chiến lược dự báo', 'Tổng 10 bước ở 30 giây; dự báo trực tiếp ở 5 phút', 'Bài báo §6.1'],
  ['update', 'Chiến lược cập nhật', 'Cập nhật trạng thái, không fit lại', 'Giả định triển khai'],
  ['enforce_stationarity', 'Ràng buộc tính dừng', 'Bật hoặc tắt', 'Mặc định statsmodels'],
  ['enforce_invertibility', 'Ràng buộc tính khả nghịch', 'Bật hoặc tắt', 'Mặc định statsmodels'],
  ['maxiter', 'Số vòng tối ưu tối đa', 'Số nguyên ≥ 1', 'Đề xuất triển khai'],
]

export function defaultConfiguration(stage, context, links = {}) {
  const anchor = context.anchor
  if (stage === 'ha') return {
    anchor, start: context.split.train.start, end: context.split.train.end_exclusive,
    slot_minutes: 5, grouping: 'all', missing: 'exclude',
  }
  if (stage === 'arima') return {
    anchor, ha_id: links.ha || '', p: 4, d: 1, q: 0, resolution: 30, history_hours: context.split.train_days * 24,
    trend: 'n', transform: 'sqrt', strategy: 'recursive_sum', update: 'filter_only',
    enforce_stationarity: true, enforce_invertibility: true, maxiter: 50,
  }
  if (stage === 'forecast') return {
    anchor, ha_id: links.ha || '', arima_id: links.arima || '', include_ha: false, include_arima: false, forests: {},
    start: context.split.test.start, end: context.split.test.end_exclusive,
  }
  return { anchor, forecast_id: links.forecast || '', metrics: [...EVALUATION_METRICS] }
}

