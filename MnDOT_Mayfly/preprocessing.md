# Tiền xử lý MnDOT Mayfly

[Weerasekera và cộng sự (2020), mục 3.2](https://doi.org/10.1155/2020/7057519) dùng Winsorization phía trên tại phân vị 99,97%. Bản tái lập thu nhỏ áp dụng cho Volume của năm detector I‑94 WB; việc fit ngưỡng riêng theo detector chỉ dùng Train là quy định triển khai của dự án. Không gộp làn và không áp dụng Min–Max Scaling, Temporal Aggregation, tạo đặc trưng hay huấn luyện.

## Dữ liệu và quy tắc

- Dùng các CSV hằng ngày đã kiểm tra ở độ phân giải 30 giây. Train: 01–20/04/2016. Test: 21–30/04/2016. Cột thời gian giữ đồng hồ địa phương của kho.
- Giữ nguyên nguồn. Loại dòng trùng hoàn toàn. Giữ các dòng khác nhau trùng khóa, gắn `conflicting_key` và không cho tham gia tính ngưỡng hay cửa sổ dự báo.
- Giá trị âm, không hữu hạn, không phải số, Volume không nguyên ở nguồn và Occupancy ngoài [0, 100] chuyển thành null ở cột đã làm sạch. Giá trị gốc vẫn nằm trong `volume_raw` và `occupancy_raw`. Không thay null bằng 0 và không tạo dòng thay thế cho mốc thiếu.
- Với từng detector, phân vị nội suy tuyến tính trên Volume hợp lệ trong Train có thể là số thập phân. Thay Volume vượt ngưỡng bằng chính ngưỡng, không làm tròn. Dùng nguyên ngưỡng cho Test. Occupancy không Winsorize.
- `eligible` đánh dấu dòng đủ hai phép đo, có khóa và mốc hợp lệ. Ở giai đoạn sau, phải kiểm tra cả lưới thời gian và cờ này khi tạo cửa sổ; không đưa giá trị đã đánh dấu thiếu vào mô hình.

## Chạy lại và xem kết quả

Từ thư mục dự án, chạy bằng Python có các gói trong [requirements.txt](assessment/requirements.txt):

```text
python MnDOT_Mayfly/scripts/preprocess_mayfly.py
```

[Mã nguồn](scripts/preprocess_mayfly.py) mặc định xuất bộ kết quả sang [thư mục phục vụ web](../FE/public/mayfly-preprocessing/). Có thể truyền `--output` để ghi sang thư mục riêng. Nút **Kiểm tra tiền xử lý** mở kết quả đã tính cho bản MnDOT Mayfly I‑94 WB, không khởi chạy huấn luyện hay tự tính lại. Chạy lại script khi thay dữ liệu nguồn. [Cấu hình và SHA-256 của các tệp nguồn](../FE/public/mayfly-preprocessing/split_config.json) xác định phiên bản đã dùng.

- [Dữ liệu tiền xử lý](../FE/public/mayfly-preprocessing/cleaned_data.parquet): trường `volume_before_winsorization` lưu Volume đã làm sạch trước chặn; `volume` lưu kết quả sau chặn.
- [Báo cáo](../FE/public/mayfly-preprocessing/preprocessing_report.csv): số dòng, chất lượng theo detector và số thay đổi.
- [Ngưỡng](../FE/public/mayfly-preprocessing/winsorization_thresholds.csv): cùng ngưỡng Train/Test; tỷ lệ thay đổi tính trên Volume hợp lệ trong từng detector/tập.
- [Mốc thiếu](../FE/public/mayfly-preprocessing/missing_timestamps.csv) và [khóa xung đột](../FE/public/mayfly-preprocessing/conflicting_keys.csv) để kiểm tra trước khi xây dựng cửa sổ.
