# MnDOT Mayfly — dữ liệu detector 30 giây

Nguồn: [MnDOT Mayfly](https://data.dot.state.mn.us/mayfly/), [endpoint thay thế](https://iris.dot.state.mn.us/mayfly/) và [tc.sensors](https://metropolitan-council.github.io/tc.sensors/). Quy ước lưu trữ 30 giây tham chiếu [tài liệu IRIS](https://mnit-rtmc.github.io/iris/vehicle_detection.html#binned-data).

## Chạy lại

Từ thư mục `MnDOT_Mayfly`, dùng Python 3.11+:

```text
python scripts/download_mndot.py
python scripts/convert_to_csv.py
python scripts/validate_data.py
```

Có thể truyền `--start YYYY-MM-DD` cho bộ tải. Nếu không chỉ định, bộ tải chọn cửa sổ 30 ngày liên tục mới nhất tìm được trong danh mục. Dùng cấu hình IRIS và danh sách detector ở hai đầu cửa sổ để chọn năm detector chính tuyến, cùng tuyến và hướng; tọa độ lưu trong `metadata/selection.json`. Bộ tải kiểm tra một detector/ngày trước khi tải hàng loạt và sử dụng lại các JSON đã lưu khi chạy lại.

- `raw/`: phản hồi nguyên gốc (mỗi detector × ngày × biến).
- `processed/`: một CSV với các cột `timestamp,detector_id,traffic_volume,occupancy,speed`. Timestamp là đầu bin trên đồng hồ địa phương của kho, không tự gán độ lệch UTC. Dữ liệu đo giữ nguyên đơn vị và mã nguồn; không tính tốc độ thay thế, không tổng hợp, không chuẩn hóa hay nội suy. Một ngày không có mảng nào sẽ không có dòng CSV.
- `metadata/`: danh mục năm/ngày, cấu hình IRIS, vị trí detector, nhật ký tải và báo cáo chất lượng. Tỷ lệ hợp lệ tính theo số bin kỳ vọng; ô trống, mã âm và giá trị không hữu hạn được thống kê riêng. Speed không được dùng làm điều kiện hợp lệ của cặp volume–occupancy.

## Mayfly tháng 04/2016 — I-94 hướng Tây

Truy vấn trực tiếp các endpoint `years`, `dates?year=2016`, `detectors?date=20160401`, `counts?date=20160401&detector=5001` và `occupancy?date=20160401&detector=5001`. Hai mảng mẫu có 2.880 phần tử; theo quy ước [IRIS về dữ liệu theo bin](https://mnit-rtmc.github.io/iris/vehicle_detection.html#binned-data), mỗi mốc là đầu bin, từ 00:00:00 đến 23:59:30 theo đồng hồ địa phương của kho. Không gán độ lệch UTC khi API không cung cấp.

Các detector 5001, 940, 927, 953 và 961 nằm trên I-94 hướng Tây theo [cấu hình IRIS](https://data.dot.state.mn.us/iris_xml/metro_config.xml.gz); vị trí nút và kết quả lấy mẫu 3 ngày lưu trong `metadata/mayfly_201604_selection.json` và `metadata/mayfly_201604_probe.json`. Đây là vị trí của cấu hình hiện hành, không phải phép đo tọa độ lịch sử. Occupancy của bản Mayfly là phần trăm do API trả, khác với số lượt quét của bộ UMD. Không tải Speed cho bản này.

```text
python scripts/download_mndot.py --april-2016
python scripts/convert_to_csv.py --april-2016
python scripts/validate_data.py --april-2016
```

Khi kết nối terminal không ổn định, các phản hồi API được tải bằng trình duyệt và lưu thành JSON riêng theo ngày, detector và biến. Bộ tải trong terminal kiểm tra lại JSON đã lưu và chỉ yêu cầu qua mạng những tệp còn thiếu. CSV riêng của Mayfly là `processed/mndot_mayfly_i94_wb_201604_30s.csv`.

### Phiên bản CSV có tọa độ

- Tệp tháng: `processed/mayfly_201604_with_coordinates/mndot_mayfly_i94_wb_201604_30s_with_coordinates.csv`.
- 30 tệp theo ngày: `processed/mayfly_201604_with_coordinates/sessions/`.

Thứ tự cột: `timestamp,detector_id,traffic_volume,occupancy,latitude,longitude`. Nối many-to-one theo `detector_id` với `metadata/detector_metadata.csv`: bảng metadata có đúng một dòng cho mỗi detector và tất cả các dòng lưu lượng đều khớp. Bản mới giữ đủ 30 ngày (01–30/04/2016) và 432.000 dòng; thứ tự dòng và giá trị bốn cột gốc không đổi, kể cả ô trống. Dữ liệu raw, CSV gốc và tệp metadata được giữ nguyên.

`latitude` và `longitude` là tọa độ **nút mặt cắt** (`r_node`) từ cấu hình IRIS ngày **30/12/2026**, không phải vị trí riêng của từng làn. Chưa xác minh được tọa độ chính xác tại thời điểm thu thập **tháng 04/2016**. Hai cột chỉ bổ sung metadata vị trí và chưa được đưa vào tập đặc trưng huấn luyện mô hình.

## Bộ dự phòng UMD 2018

Khi API không truy cập được trong lần thử trước, bộ dự phòng được tải từ [kho nhị phân UMD TDRL](https://www.d.umn.edu/tdrl/traffic/), không phải JSON từ API.

Đã tải 30 tệp `.traffic` gốc từ 12/01/2018 đến 10/02/2018. Chọn các detector 1635, 1641, 1645, 1678 và 1719 ở hướng Đông I-394 theo [sơ đồ lịch sử, Hình 6](https://rosap.ntl.bts.gov/view/dot/18084/dot_18084_DS1.pdf#page=85), rồi đối chiếu ID trong cả 30 tệp. Chưa xác nhận tọa độ riêng của từng detector vào năm 2018.

CSV `processed/mndot_umd_30s.csv` có 432.000 dòng, 5 cột. Occupancy là số lần quét bị chiếm dụng trong 30 giây (`c30`, 0–1800), không phải phần trăm. Speed để trống vì không có tệp tốc độ tương ứng. Các mã âm và số đo ngoài miền được giữ nguyên để kiểm tra, không nội suy. Trong 432.000 cặp volume–occupancy có 100 cặp thiếu hoặc không hợp lệ (0,0231%); không có timestamp thiếu, trùng trong cùng detector hoặc lệch bước 30 giây.

Để dựng lại CSV từ các tệp gốc đã tải và kiểm tra:

```text
python scripts/convert_umd_archive.py
python scripts/validate_data.py --umd
```

Tệp `metadata/umd_manifest.json` ghi URL nguồn và kích thước từng archive; `metadata/umd_quality_report.json` chứa kết quả theo detector.
