# Xây dựng đặc trưng không gian và thời gian

[Weerasekera và cộng sự (2020), mục 3.2](https://doi.org/10.1155/2020/7057519) dùng 20 bước lịch sử của Volume và Occupancy, với mốc dự báo trượt mỗi 30 giây. Bản Mayfly giữ cùng nguyên tắc với năm detector cấp làn: 961, 953, 940, 5001, 927. Tổng cộng mỗi mẫu có 200 đặc trưng và một cột `forecast_origin`.

| Configuration | Độ phân giải | Input Steps | Lịch sử | Số đặc trưng |
|---|---|---|---|---|
| A1 | 30 giây | 20 | 10 phút | 200 |
| A2 | 5 phút | 20 | 100 phút | 200 |
| A3 | 15 phút | 20 | 300 phút | 200 |

## Căn chỉnh và tính hợp lệ

Tại mốc `t`, lag `k` lấy kết quả từ cửa sổ `[t − kΔ, t − (k − 1)Δ)`, trong đó `Δ` là độ phân giải. Lag 1 có `window_end = t`, kể cả ở A1 nơi timestamp gốc của aggregate là đầu bin. Ví dụ A2 tại 08:00 lấy Lag 1 là 07:55–08:00 và Lag 20 là 06:20–06:25; khoảng cách giữa các lag là 5 phút, không phải 30 giây.

Danh sách mốc ứng viên là lưới 30 giây. Các mốc có ít nhất một cửa sổ không hợp lệ hoặc thiếu một trong 200 giá trị bị loại thay vì điền 0; do đó các dòng hợp lệ còn lại có thể có khoảng trống. Việc loại mốc được thực hiện riêng cho mỗi cấu hình. Chưa lấy giao mốc cho thí nghiệm mô hình.

Mỗi đặc trưng có dạng `D940_volume_lag01` hoặc `D940_occupancy_lag20`. Không sinh Target hay chia lại tập ở đây: mốc cuối có thể là 00:00 ngày 01/05 (biên phải của bin cuối tháng), không khẳng định có dữ liệu tương lai để làm nhãn. Không thay đổi kết quả tổng hợp hoặc chuẩn hóa.

## Chạy lại và sử dụng

Từ thư mục dự án, chạy bằng Python đã cài [các gói Mayfly](assessment/requirements.txt):

```text
python MnDOT_Mayfly/scripts/build_mayfly_features.py
```

[Mã nguồn](scripts/build_mayfly_features.py) đọc Parquet tổng hợp hiện có và ghi sang [thư mục đặc trưng riêng](../FE/public/mayfly-spatiotemporal-features/). Có thể truyền `--input` và `--output`. [Manifest](../FE/public/mayfly-spatiotemporal-features/feature_manifest.csv) ghi cấu hình, số mốc, tên tệp và checksum nguồn/đầu ra.

Trên web, mở **Tổng hợp dữ liệu theo thời gian → Xây dựng đặc trưng**. Mốc dự báo cho mỗi ngày chỉ liệt kê các mẫu có đủ 200 giá trị. Bảng trình bày 20 lag của detector được chọn; tệp Parquet bao gồm toàn bộ năm detector.
