# Chia dữ liệu huấn luyện và kiểm thử

[Weerasekera và cộng sự (2020), mục 3.2](https://doi.org/10.1155/2020/7057519) dùng 20 ngày đầu để huấn luyện và 10 ngày còn lại để kiểm thử. Bản MnDOT áp dụng cùng phân chia theo ngày, với quy tắc loại nhãn vượt ranh giới để giữ hai tập tách biệt.

## Quy ước phân chia

- Mốc chia: **21/04/2016 00:00:00**, theo đồng hồ địa phương trong dữ liệu. Train: 01–20/04. Test: 21–30/04.
- Khoảng nhãn là `[target_start, target_end)`. Một nhãn kết thúc đúng tại mốc chia thuộc Train nếu nó bắt đầu trước ranh giới. Nhãn bắt đầu đúng tại mốc chia thuộc Test. Loại nhãn bắt đầu trước và kết thúc sau ranh giới.
- Cho phép Input của Test nhìn lùi sang những quan sát đã có ở cuối Train. Không dùng nhãn Test để tạo Input. Không xáo trộn hoặc đặt chỉ tiêu số dòng theo tỷ lệ ngày.
- X chứa đúng 200 cột theo thứ tự nguồn. y chứa một biến `target_volume`; `forecast_origin` là index của y để nhận diện từng dòng và không nằm trong X. X và y giữ nguyên cùng thứ tự dòng.
- `common_test_origins.parquet` là giao mốc Test của A1, A2, A3 cho cùng detector, không dùng để cắt bớt ba tệp Test riêng.

## Kết quả với detector mục tiêu 940

| Configuration | Train | Test | Nhãn cắt ranh giới |
|---|---:|---:|---:|
| A1 | 56.618 | 27.843 | 9 |
| A2 | 51.586 | 25.189 | 9 |
| A3 | 42.179 | 21.090 | 9 |

Giao Test có **21.090 mốc**. Đây là số mẫu thực tế sau kiểm tra, không phải tỷ lệ cố định trên số mẫu.

## Sử dụng và chạy lại

Trên web, mở **Xây dựng Target → Chia dữ liệu huấn luyện và kiểm thử**. Detector đã chọn được mang sang trang phân chia. Bảng xem trước theo cấu hình và tập; các cột biểu diễn lại giá trị đã đối chiếu từ các cửa sổ tổng hợp sẵn, theo đúng thứ tự của X. Nút tải xuất X/y của cấu hình đang chọn.

```text
python MnDOT_Mayfly/scripts/split_mayfly_train_test.py
```

[Mã nguồn](scripts/split_mayfly_train_test.py) chỉ kiểm tra và chia supervised dataset hiện có. [Thư mục đầu ra](../FE/public/mayfly-train-test/) có A1/A2/A3 dành cho detector mặc định và các thư mục detector còn lại, [cấu hình](../FE/public/mayfly-train-test/split_config.json), [báo cáo](../FE/public/mayfly-train-test/split_report.csv) và [giao mốc Test mặc định](../FE/public/mayfly-train-test/common_test_origins.parquet). Chưa tách Validation, chuẩn hóa hay huấn luyện.
