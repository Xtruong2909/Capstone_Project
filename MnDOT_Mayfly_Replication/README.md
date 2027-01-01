# MnDOT Mayfly — tái lập có điều chỉnh

Luồng tái lập tương tác đã được gỡ khỏi giao diện web. Tài liệu này chỉ mô tả bản thí nghiệm dòng lệnh và kết quả đã lưu.

## Căn cứ và giới hạn

[Weerasekera và cộng sự (2020)](https://onlinelibrary.wiley.com/doi/10.1155/2020/7057519), §3.1–3.2: Auckland, 45 đoạn, 20 bước lịch sử Volume và Occupancy, lấy mẫu trượt 30 giây ở cả ba độ phân giải; nhãn 5 phút tiếp theo, dự báo ở các đoạn 20–25. Bài nêu tổng Volume và trung bình Occupancy **qua làn**, winsorization phía trên 99,97%, scale đầu vào [0,1] từ Train, không biến đổi dừng hóa, 20 ngày đầu huấn luyện và hiệu chỉnh, 10 ngày cuối kiểm thử. §4.3: RF 100 cây và bootstrap. §5–6.1: Accuracy, MAE, RMSE, lặp khởi tạo; Bảng 1 thống kê qua các đoạn. Ở đây chỉ đối chiếu MAE/RMSE, không tái lập kiểm định DM hay Accuracy.

Các lựa chọn MnDOT không phải thông số công bố: phép cộng/trung bình **theo thời gian**, quy ước khoảng nửa mở, xử lý thiếu, ngưỡng theo detector chỉ trên Train, không chặn nhãn, giao mốc chung, tách Validation, seed 42 và n_jobs −1. Tham số mặc định scikit-learn sử dụng: squared_error, max_depth=None, min_samples_split=2, min_samples_leaf=1, max_features=1.0 (tỷ lệ thực). Không quy các giá trị này cho bài gốc. Vì cùng số bước nhưng lịch sử khác nhau, không thể tách riêng tác động của độ phân giải. Nhãn chồng lấn không độc lập.

### Vì sao mất mẫu?

Ở lần kiểm tra đủ tháng với mặc định, 199 dòng có lỗi không tương đương 199 mẫu huấn luyện. Trong 86.400 mốc, 27 mốc vượt biên nhãn, 42 mốc tiếp theo thiếu y, 600 mốc đầu chưa đủ lịch sử 300 phút và 22.471 mốc còn lại thiếu X ở RF_15min. Còn 63.260 mốc chung (33.883/8.287/21.090). X 30 giây và 5 phút riêng lẻ có nhiều mốc hơn; loại thêm để so sánh công bằng. Các nhóm nguyên nhân loại trừ lẫn nhau.

## Phiên bản dòng lệnh riêng (cấu hình cố định)

Dùng Python 3.11 và cài các gói trong [requirements.txt](requirements.txt) vào môi trường thí nghiệm.

```powershell
python MnDOT_Mayfly_Replication/run_pipeline.py
python -m unittest discover -s MnDOT_Mayfly_Replication/tests -v
```

Dùng `--source` nếu 30 CSV được lưu ở đường dẫn khác. [Cấu hình](../BE/app/services/mayfly/experiment_config.json) cố định các mốc, biến, detector và tham số. Pipeline tạo dữ liệu tích hợp/làm sạch, dữ liệu tổng hợp, đặc trưng chưa scale và danh sách các mốc theo tập trong `data/`; dòng trong từng NPZ có cùng thứ tự với `data/splits/forecast_origins.csv`. Bộ mô hình joblib chứa cả scaler; không cần fit scaler lại khi dự báo.

- [Chất lượng dữ liệu](reports/data_quality_report.md)
- [Tiền xử lý](reports/preprocessing_report.md)
- [Huấn luyện và đánh giá](reports/experiment_report.md)
- [Đối chiếu bài báo và kết luận](reports/replication_report.md)
- [Kiểm thử rò rỉ](reports/leakage_check_report.md)
