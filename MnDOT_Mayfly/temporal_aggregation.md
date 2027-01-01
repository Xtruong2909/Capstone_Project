# Tổng hợp dữ liệu theo thời gian

## Phương pháp tham chiếu

[Weerasekera và cộng sự (2020), mục 3.2](https://doi.org/10.1155/2020/7057519) dùng cửa sổ trượt để duy trì nhịp 30 giây cho cả ba độ phân giải. Số mẫu trong bài báo đã tính các bước lịch sử và nhãn; không dùng chúng làm số bản ghi kỳ vọng của giai đoạn tổng hợp này. Bản MnDOT thu nhỏ lấy Volume và Occupancy đã tiền xử lý của năm detector I-94 WB, không gộp làn.

## Quy ước cửa sổ

Timestamp gốc trong bản trích xuất là **đầu bin 30 giây** theo đồng hồ địa phương. Lưới từ 01/04/2016 00:00:00 đến 30/04/2016 23:59:30 bao phủ đến 01/05/2016 00:00:00 (biên phải, không gồm bin nào của tháng 5). Quy ước này theo cấu hình thu thập và cách dựng CSV Mayfly; xem thêm [IRIS – Binned Data](https://mnit-rtmc.github.io/iris/vehicle_detection.html#binned-data).

- **30 giây:** giữ nguyên timestamp gốc và hai số đo. Trường `window_end` là timestamp + 30 giây.
- **5 phút:** dùng 10 bin trước mốc kết thúc, cộng Volume và lấy trung bình Occupancy.
- **15 phút:** dùng 30 bin trước mốc kết thúc, cùng phép tính.
- Với cửa sổ tổng hợp, `timestamp = window_end` và miền là `[window_start, window_end)`. Mốc kết thúc kế tiếp dịch 30 giây. Không cộng bin bắt đầu tại mốc kết thúc. Cửa sổ có thể đi qua nửa đêm hoặc ranh giới Train/Test nếu chỉ dùng dữ liệu quá khứ hiện có; bước này không gán tập hay tạo mẫu supervised.
- Trước khi tính, căn lưới 30 giây độc lập theo detector. Bin thiếu, xung đột, hoặc bị tiền xử lý đánh dấu không hợp lệ không được bù. Giữ các mốc cửa sổ trong phạm vi thời gian, nhưng kết quả 5/15 phút để null nếu số bin hợp lệ nhỏ hơn kích thước cửa sổ.

Volume có đơn vị xe trên cửa sổ của từng độ phân giải, Occupancy có đơn vị %. Không quy đổi Volume ra xe/giờ, không chuẩn hóa, không tính lại Winsorization.

## Kết quả và đối chiếu

| Độ phân giải | Tổng cửa sổ | Hợp lệ | Không hợp lệ |
|---|---:|---:|---:|
| 30 giây | 432.000 | 431.801 | 199 |
| 5 phút | 431.955 | 430.364 | 1.591 |
| 15 phút | 431.855 | 428.223 | 3.632 |

Ví dụ detector **961**, ngày 01/04/2016:

| Cửa sổ | Các mốc nguồn được phép | Volume | Occupancy |
|---|---|---:|---:|
| 00:00–00:05 | 00:00:00 đến 00:04:30, 10 bin | 24 xe | 2,822% |
| 00:00–00:15 | 00:00:00 đến 00:14:30, 30 bin | 57 xe | 2,4827% |

Mã xuất [bảng đối chiếu](../FE/public/mayfly-temporal-aggregation/aggregation_validation.csv) cho 105 cửa sổ thực, gồm cửa sổ đầu/cuối và cửa sổ có bin không hợp lệ. Mỗi mẫu ghi mốc nguồn đầu/cuối, kết quả tính độc lập và kết luận khớp hay không. [Báo cáo](../FE/public/mayfly-temporal-aggregation/aggregation_report.csv) thống kê theo detector và độ phân giải.

## Chạy lại và sử dụng trên web

Từ thư mục dự án, dùng Python đã cài [các gói đánh giá Mayfly](assessment/requirements.txt):

```text
python MnDOT_Mayfly/scripts/aggregate_mayfly_time.py
```

[Mã Python](scripts/aggregate_mayfly_time.py) đọc Parquet và cấu hình từ thư mục tiền xử lý, ghi sang [thư mục tổng hợp riêng](../FE/public/mayfly-temporal-aggregation/). Có thể truyền `--input` và `--output`. [Cấu hình](../FE/public/mayfly-temporal-aggregation/aggregation_config.json) ghi checksum nguồn và các quy ước thực nghiệm.

Nút **Tổng hợp theo thời gian** mở kết quả đã tính. Bộ lọc và bảng trên web dùng `window_end` ở cả ba độ phân giải. Mốc 00:00 của ngày kế tiếp có thể xuất hiện khi xem cả ngày: đó là cuối cửa sổ, không phải bin mới. Các tệp Parquet giữ nguyên timestamp gốc và cột `window_end` để căn chỉnh, cùng các cờ hợp lệ đã tính.
