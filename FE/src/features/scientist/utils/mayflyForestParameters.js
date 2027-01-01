export const PARAMETERS = [
  { name: 'n_estimators', value: '100', source: 'Bài báo §4.3', range: 'Số nguyên ≥ 1', meaning: 'Số cây', effect: 'Nhiều cây thường ổn định hơn, nhưng tốn thời gian và bộ nhớ.' },
  { name: 'max_depth', value: '3', source: 'Đề xuất chạy thử', range: 'Số nguyên ≥ 1 hoặc trống', meaning: 'Độ sâu tối đa', effect: 'Giới hạn độ sâu giảm độ phức tạp; trống là không giới hạn.' },
  { name: 'min_samples_split', value: '2', fraction: true, range: 'Số nguyên ≥ 2 hoặc tỷ lệ (0, 1]', meaning: 'Mẫu tối thiểu để chia nút', effect: 'Tăng giá trị giúp hạn chế chia nút nhỏ.' },
  { name: 'min_samples_leaf', value: '1', fraction: true, range: 'Số nguyên ≥ 1 hoặc tỷ lệ (0, 0.5]', meaning: 'Mẫu tối thiểu tại lá', effect: 'Lá lớn hơn cho dự báo mượt hơn.' },
  { name: 'max_features', value: '1.0', fraction: true, range: 'Số nguyên 1–200, tỷ lệ (0, 1], sqrt, log2 hoặc trống', meaning: 'Số đặc trưng xét khi chia nút', effect: 'Xét ít đặc trưng hơn có thể giảm tương quan giữa các cây.' },
  { name: 'bootstrap', value: 'true', choices: ['true', 'false'], source: 'Bài báo §4.3', range: 'Boolean', meaning: 'Lấy mẫu có hoàn lại', effect: 'Mỗi cây học trên mẫu Bootstrap khi bật.' },
  { name: 'criterion', value: 'squared_error', choices: ['squared_error', 'absolute_error', 'poisson'], range: 'Chuỗi trong danh sách', meaning: 'Tiêu chí chia nút', effect: 'Quyết định cách đo chất lượng phép chia; Poisson cần Target không âm.' },
  { name: 'max_samples', value: '1.0', fraction: true, range: 'Số nguyên 1–số mẫu Train, tỷ lệ (0, 1] hoặc trống', meaning: 'Kích thước mẫu Bootstrap', effect: '1.0 hoặc trống lấy số lượt bằng kích thước Train; không dùng khi tắt Bootstrap.' },
  { name: 'random_state', value: '42', source: 'Đề xuất tái lập', range: 'Số nguyên 0–4.294.967.295', meaning: 'Hạt giống ngẫu nhiên', effect: 'Cố định ngẫu nhiên để có thể chạy lại cấu hình.' },
  { name: 'n_jobs', value: '-1', source: 'Đề xuất triển khai', range: '-1 hoặc số nguyên ≥ 1', meaning: 'Mức song song', effect: '-1 dùng mọi CPU khả dụng; ảnh hưởng thời gian, không thay đổi mục tiêu huấn luyện.' },
]

export const DEFAULT_FOREST = Object.fromEntries(PARAMETERS.map(field => [field.name, field.value]))

const OPTIONAL = new Set(['max_depth', 'max_samples', 'max_features'])
export function forestPayload(fields) {
  return Object.fromEntries(PARAMETERS.map(field => {
    if (field.name === 'max_samples' && fields.bootstrap === 'false') return [field.name, null]
    const value = fields[field.name]?.trim() ?? ''
    if (value === '') {
      if (OPTIONAL.has(field.name)) return [field.name, null]
      throw new Error('Cần nhập giá trị cho ' + field.name)
    }
    if (field.name === 'bootstrap') return [field.name, value === 'true']
    if (field.name === 'criterion' || ['sqrt', 'log2'].includes(value) && field.name === 'max_features') return [field.name, value]
    if (field.fraction && /^\d*\.\d+$/.test(value)) return [field.name, value.startsWith('.') ? '0' + value : value]
    if (!/^-?\d+$/.test(value) || !Number.isSafeInteger(Number(value))) {
      throw new Error('Giá trị không hợp lệ: ' + field.name)
    }
    return [field.name, Number(value)]
  }))
}

export function forestFields(params, types = {}) {
  return Object.fromEntries(PARAMETERS.map(({ name }) => {
    const value = params[name]
    const text = value == null ? '' : String(value)
    return [name, types[name] === 'float' && Number.isInteger(value) ? text + '.0' : text]
  }))
}
