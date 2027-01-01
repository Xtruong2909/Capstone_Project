# Xây dựng giá trị cần dự báo

[Weerasekera và cộng sự (2020), mục 3.1–3.2](https://doi.org/10.1155/2020/7057519) dự báo Volume hoặc Occupancy của một đoạn đường trong 5 phút kế tiếp, với cùng khoảng đầu ra cho các độ phân giải đầu vào. Bản MnDOT dự báo Volume cấp làn. Thứ tự thượng lưu → hạ lưu **961 → 953 → 940 → 5001 → 927** được đối chiếu hướng WB, liên kết vị trí kề nhau và tọa độ trong [metadata IRIS đã lưu](assessment/detector_metadata.csv). Snapshot này không xác minh độc lập vị trí từng làn vào tháng 04/2016. Detector 940 nằm giữa và là mặc định của bản thu nhỏ, không phải vị trí trong nghiên cứu gốc.

## Quy ước và kiểm tra

- Tại Forecast Origin `t`, cộng đúng 10 bin Volume đã tiền xử lý của detector được chọn trong `[t, t + 5 phút)`, lưới 30 giây. Không lấy bin bắt đầu ở `t + 5 phút`. Dùng cột Volume sau Winsorization đã lưu, không tính lại ngưỡng.
- Không điền thiếu. Nhãn dựa trên tính hợp lệ của Volume và khóa thời gian; thiếu Occupancy không tự làm nhãn Volume mất hiệu lực. Giữ nguyên quy tắc 200 đầu vào hợp lệ của giai đoạn Feature Engineering.
- Ghép nhãn duy nhất theo Forecast Origin trong phạm vi của detector được chọn. Tại cùng detector và mốc, giá trị Target chung giữa A1, A2 và A3; số mẫu có thể khác do các tập mốc đầu vào khác nhau. Không ép lấy giao giữa các cấu hình ở bước này.
- Đầu vào dùng các cửa sổ kết thúc không muộn hơn `t`; nhãn chỉ lấy bin bắt đầu từ `t`. Target cuối cùng có thể kết thúc đúng biên phải của dataset. Không tạo mẫu vượt biên.
- Các cột định danh gồm `forecast_origin`, `target_detector`, `target_start` và `target_end`. Chúng không thuộc 200 đặc trưng. Cột nhãn là `target_volume`.

## Chạy lại và mở trên web

Từ thư mục dự án, chạy bằng Python có [các gói Mayfly](assessment/requirements.txt):

```text
python MnDOT_Mayfly/scripts/build_mayfly_targets.py
```

[Mã nguồn](scripts/build_mayfly_targets.py) đọc các tệp tiền xử lý và đặc trưng đã tạo, đối chiếu checksum trước khi ghép và ghi kết quả sang [thư mục Target riêng](../FE/public/mayfly-target-construction/). Ba tệp `supervised_*.parquet` ở thư mục gốc dành cho detector 940; lựa chọn detector khác có tệp tương ứng trong thư mục con. [Target chung](../FE/public/mayfly-target-construction/target_data.parquet) chứa các nhãn hợp lệ của cả năm detector, độc lập với cấu hình đầu vào.

Trên web, chọn **Xây dựng đặc trưng → Xây dựng Target**. Chọn detector mục tiêu sau khi xem thứ tự không gian, rồi chọn A1/A2/A3, ngày và khoảng giờ. Ba tệp tải xuống tương ứng với detector đang chọn. [Báo cáo kiểm tra](../FE/public/mayfly-target-construction/sample_validation_report.csv) lưu số mẫu giữ lại và lý do loại ngoài giao diện.

Với detector 940, A1 có 84.470 mẫu, A2 có 76.784 mẫu và A3 có 63.278 mẫu. Không chia Train/Test, chuẩn hóa hoặc huấn luyện ở giai đoạn này.
