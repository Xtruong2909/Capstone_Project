# Data Understanding & Data Quality Assessment — MnDOT Mayfly

**Kết luận: chưa đủ điều kiện gộp làn theo thiết kế tái lập.** Dữ liệu đã kiểm tra có 30 ngày, độ phân giải 30 giây và hai phép đo cần thiết, nhưng chỉ có 5 detector, mỗi detector đo một làn ở một station khác nhau. Chưa chọn hành lang 45 station. Không tạo segment giả, thay đổi dữ liệu nguồn hoặc chuyển sang gộp làn.

## Cấu hình tham chiếu

**Mục tiêu:** xác định phần phương pháp cần đối chiếu ở giai đoạn tìm hiểu và đánh giá dữ liệu.

**Cách thực hiện:** đối chiếu §3.1 và §3.2 của [Weerasekera, Sridharan và Ranjitkar (2020)](https://doi.org/10.1155/2020/7057519).

**Kết quả:** bài báo dùng 45 đoạn trên khoảng 30 km SH1 ở Auckland, số đo 30 giây trong 30 ngày tháng 04/2016. Volume và Occupancy thu theo làn. Cách xây dựng số đo cấp đoạn trong bài báo là cộng Volume và lấy trung bình Occupancy qua các làn. Vị trí dự báo là các đoạn 20–25 và số bước lịch sử là 20.

**Nhận xét:** gần 30 km là đặc điểm tuyến tham chiếu, không phải ngưỡng cứng cho MnDOT. Việc sàng lọc station chính tuyến cùng chiều, đối chiếu metadata đúng thời kỳ và kiểm tra đầy đủ từng làn là tiêu chí kiểm tra bổ sung của bản tái lập. Không gộp làn hay xây dựng đầu vào, nhãn ở giai đoạn này.

## Nguồn và quy ước dữ liệu

**Mục tiêu:** xác minh nguồn gốc, đơn vị và cách lấy dữ liệu.

**Cách thực hiện:** đối chiếu [Mayfly API](https://data.dot.state.mn.us/mayfly/), [tc.sensors](https://metropolitan-council.github.io/tc.sensors/reference/pull_sensor.html), [cấu hình IRIS qua tc.sensors](https://metropolitan-council.github.io/tc.sensors/reference/pull_configuration.html), [tài liệu IRIS](https://mnit-rtmc.github.io/iris/vehicle_detection.html) và các mảng JSON trong kho địa phương.

**Kết quả:** Mayfly phân phối mảng JSON theo ngày, detector và biến. Truy vấn `years` và `dates` liệt kê phạm vi; `detectors` là danh sách có dữ liệu, không phải danh mục station/làn; `corridors` liệt kê hành lang cấu hình theo ngày. `counts` và `occupancy` trả số đo của detector/ngày. Volume là số xe/bin 30 giây, không phải xe/giờ. Occupancy của Mayfly là phần trăm thời gian chiếm dụng; trường Occupancy nhị phân IRIS dùng số lần quét nên không được áp đơn vị đó cho bản CSV này. Danh mục năm **đã lưu** có giá trị nhỏ nhất 1993, lớn nhất 2026; không suy ra năm nào cũng có hoặc từng detector có đủ toàn kỳ.

**Nhận xét:** MnDOT thu dữ liệu cảm biến cố định; [tc.sensors](https://github.com/Metropolitan-Council/tc.sensors) tài liệu hóa mạng vòng cảm ứng, còn IRIS hỗ trợ cả radar và phần cứng khác. Chưa có bằng chứng xác nhận công nghệ của từng detector trong mẫu vào tháng 04/2016. IRIS nhị phân dùng mã âm như −1 cho dữ liệu thiếu; không tìm thấy mã âm trong bản Mayfly đã kiểm tra. Số 0 là hợp lệ; hơn 100% ở Occupancy bị báo lỗi, không tự diễn giải là một mã cụ thể.

## Cấu trúc bản dữ liệu hiện có

**Mục tiêu:** kiểm tra trực tiếp đáp ứng của dữ liệu trước khi xem xét lựa chọn hành lang.

**Cách thực hiện:** đọc 30 CSV ngày, đối chiếu từng giá trị theo khóa detector + thời gian với 300 mảng JSON gốc và ghi SHA-256.

**Kết quả:** 30 CSV × 14.400 dòng = **432.000 dòng**, 6 cột, 5 detector, 5 station đối chiếu được trong metadata. Có 150 mảng Counts và 150 mảng Occupancy, mỗi mảng 2.880 phần tử. Các giá trị Volume/Occupancy trong CSV khớp JSON, kể cả vị trí null. Xem [Data dictionary](data_dictionary.csv) và [manifest đánh giá](dataset_config.json).

**Nhận xét:** [Parquet](normalized_data.parquet) chỉ chuẩn hóa tên/kiểu cột và nối metadata. Nó giữ 432.000 dòng, ô trống và giá trị ngoài miền; cột segment trống. Không scale, điền thiếu hoặc loại ngoại lệ.

## Cấu trúc không gian

**Mục tiêu:** xác định đơn vị quan sát và mức phủ làn.

**Cách thực hiện:** nối ID CSV với metadata IRIS đã tải ngày 30/12/2026; đối chiếu loại vị trí đo, làn, chiều đi và thứ tự địa lý của các vị trí quan sát, không sắp theo ID.

**Kết quả:** detector đo ở một làn; station là mặt cắt tập hợp các detector cùng chiều; segment là đơn vị phân tích của bài báo, không đồng nhất với từng detector. Cả 5 mẫu có `abandoned=f` trong snapshot, loại mainline. Cột làn đánh số từ phải sang trái. Chiều WB, thứ tự thượng lưu → hạ lưu:

| Station | Detector | Vị trí | Làn đo / số làn cấu hình |
|---|---:|---|---:|
| S226 | 961 | Winnetka Ave | 1 / 3 |
| S224 | 953 | Boone Ave | 1 / 3 |
| S220 | 940 | U.S. 169 | 2 / 4 |
| S218 | 5001 | Ximinies Ln | 4 / 4 |
| S216 | 927 | Hemlock Ln | 1 / 3 |

**Nhận xét:** [Metadata detector](detector_metadata.csv) ghi tọa độ nút station, không phải tọa độ riêng của làn. Vị trí, cấu hình làn và trạng thái hoạt động lịch sử chưa được xác minh đầy đủ. Trong mẫu, mỗi mốc ở mỗi station chỉ có bản ghi từ **một làn**, không phải đã đo đủ 3–4 làn. Không kết luận các làn không có trong bản trích xuất bị lỗi cảm biến.

## Sàng lọc hành lang

**Mục tiêu:** tìm một đoạn chính tuyến gồm ít nhất 45 station cùng chiều, có đủ số đo theo làn trong 30 ngày.

**Cách thực hiện:** kiểm tra nguồn cấu hình [IRIS XML](https://data.dot.state.mn.us/iris_xml/), [danh mục MnDOT Data Tools](https://data.dot.state.mn.us/datatools/) và metadata có trong kho; thử tải cấu hình đô thị và truy vấn `corridors?date=20160401` trên hai máy chủ Mayfly chính thức. Nếu lấy được cấu hình lịch sử, phải lọc bằng loại nút/station, tuyến, chiều và làn chính; dùng topo dọc tuyến, rồi kiểm tra cả hai biến từng ngày cho từng làn. Không dùng kết quả dự báo làm tiêu chí.

**Kết quả:** I-94 WB là hành lang duy nhất có station và dữ liệu Mayfly cấp làn được đối chiếu trong kho hiện tại. Cả hai máy chủ đều hết thời gian chờ ở lần thử tải cấu hình và hành lang lịch sử. Danh sách detector đã lưu cho một ngày không chứa topo hay thông tin phân làn cho toàn vùng. Không có căn cứ xác nhận số station của toàn I-94 WB, cũng chưa thể xếp hạng các freeway khác. [Bảng ứng viên](route_candidates.csv) ghi rõ 5 station quan sát, không phải toàn tuyến.

**Nhận xét:** khoảng cách đường chim bay giữa hai đầu **vùng quan sát** là khoảng 4,13 km theo snapshot; đây không phải chiều dài dọc tuyến và không so trực tiếp với ~30 km SH1. Thiếu bằng chứng đủ 45 station **không đồng nghĩa** toàn bộ kho MnDOT không có hành lang đủ chuẩn. Ưu tiên tiếp tục kiểm tra I-94 WB khi có cấu hình lịch sử hoặc danh mục chính thức có thể xác minh; nếu hành lang này không đạt, sàng lọc các tuyến chính khác với cùng tiêu chí.

## Ánh xạ segment

**Mục tiêu:** chỉ gán S01–S45 sau khi xác nhận hành lang đủ tiêu chuẩn.

**Cách thực hiện:** kiểm tra số station, mức phủ làn và khả năng chứng minh thứ tự liên tục.

**Kết quả:** [Segment mapping](segment_mapping.csv) chỉ có schema; chưa gán S01, S45 hoặc S20–S25. [Bản đồ](figures/station_map.png) chỉ biểu diễn 5 vị trí thật theo snapshot, nối minh họa theo chiều quan sát; không phải hình học đường.

**Nhận xét:** chưa thể xuất bản đồ 45 segment hoặc thống kê thiếu theo segment. Không tự giảm xuống 5 segment hay lấy station S220/detector 940 thay cho nhóm mục tiêu.

## Cửa sổ thời gian

**Mục tiêu:** kiểm tra độ dài, lưới thời gian và đồng bộ của các detector hiện có.

**Cách thực hiện:** đối chiếu khóa với lưới 30 giây khép trái, từ đầu 01/04 đến đầu 01/05/2016 theo đồng hồ địa phương, và kiểm tra DST theo vùng tham chiếu Minnesota.

**Kết quả:** 86.400 mốc/detector, từ 01/04/2016 00:00:00 đến 30/04/2016 23:59:30, 120 mốc/giờ và 2.880 mốc/ngày. Năm detector đều có đủ cùng lưới, không thiếu khóa hay lệch lưới. CSV không chứa UTC offset; đối chiếu `America/Chicago` không có ngày đổi DST trong cửa sổ này (offset tham chiếu UTC−05:00 suốt tháng). Không tự gán timezone vào dữ liệu nguồn.

**Nhận xét:** đây là cửa sổ đã xác minh cho **5 detector**, không phải cho 45 station. Nếu xác minh được cấu hình 45 segment, số bản ghi kỳ vọng **sau** gộp làn là 86.400 × 45 = **3.888.000**; số kỳ vọng cấp detector phụ thuộc tổng số làn. Xem [mức đầy đủ theo ngày](daily_completeness.csv).

## Kiểm tra Volume và Occupancy

**Mục tiêu:** xác nhận miền giá trị và phân bố hai biến.

**Cách thực hiện:** thống kê riêng từng biến trên giá trị hợp lệ, không cắt ngọn và không thêm Speed vào cấu hình.

**Kết quả:** Volume thiếu 66 ô, không có giá trị âm hoặc không nguyên. Occupancy thiếu 37 ô và có 127 giá trị trên 100%. Min của từng biến ở cả 5 detector là 0.

| Detector | Volume max / TB / trung vị (xe/30 s) | Occupancy max / TB / trung vị (%) |
|---|---:|---:|
| 961 | 29 / 7,097 / 7 | 96,50 / 7,214 / 6,17 |
| 953 | 26 / 6,521 / 6 | 94,44 / 7,747 / 6,33 |
| 940 | 21 / 4,937 / 5 | 99,94 / 6,597 / 4,72 |
| 5001 | 25 / 4,005 / 3 | 98,11 / 4,513 / 2,28 |
| 927 | 22 / 5,563 / 5 | 98,94 / 9,156 / 6,17 |

**Nhận xét:** thống kê theo làn, không dùng để so lưu lượng toàn mặt cắt. Xem [thống kê biến](variable_statistics.csv) để biết số giá trị tham gia từng phép tính.

## Chất lượng dữ liệu

**Mục tiêu:** phân biệt thiếu mốc, thiếu giá trị, trùng và vi phạm miền.

**Cách thực hiện:** kiểm tra khóa `timestamp + detector_id`; trùng hoàn toàn khác trùng khóa nhưng khác nội dung. So sánh đủ lưới và ghi các khoảng thiếu giá trị liên tục. Tỷ lệ thiếu và mức đầy đủ dùng lưới kỳ vọng; tỷ lệ trùng và lỗi miền dùng số dòng nguồn của detector. Dòng đầy đủ phải có đúng khóa và cả hai số đo hợp lệ.

**Kết quả:** không thiếu bin, không trùng khóa hay trùng toàn dòng, không có timestamp ngoài lưới. 72 dòng có ô thiếu, 127 dòng có lỗi miền. Có **199 dòng** có ít nhất một vấn đề, **431.801 dòng** có cả hai phép đo hợp lệ (**99,9539%**). Phát hiện 62 chuỗi thiếu ít nhất một số đo; dài nhất 3 bin (90 giây), có ví dụ cùng xuất hiện ở cả 5 detector trong các bin từ 10:43:30 đến 10:44:30 ngày 12/04/2016.

**Nhận xét:** bảng [chất lượng](data_quality_report.csv) gắn ID station vào kết quả từng detector, không xem đó là chất lượng của tất cả các làn trong station. Các tỷ lệ lỗi không cộng máy móc giữa các biến vì có thể trùng dòng. Xem [các khoảng thiếu](missing_intervals.csv) để khoanh vùng; chưa xử lý các khoảng này.

## Trực quan kiểm tra

**Mục tiêu:** quan sát độ phủ, phân bố và khoảng thiếu của dữ liệu thực.

**Cách thực hiện:** dựng biểu đồ từ từng bản ghi gốc hoặc số đếm chất lượng theo ngày; đường biểu diễn giữ khoảng trống ở số đo thiếu/không hợp lệ.

**Kết quả:** [bản đồ station quan sát](figures/station_map.png), [độ phủ làn](figures/station_coverage.png), [tỷ lệ thiếu theo detector](figures/missing_by_detector.png), [heatmap thiếu theo thời gian](figures/missing_heatmap.png), [bản ghi theo ngày](figures/records_by_day.png), [phân phối Volume](figures/volume_distribution.png), [phân phối Occupancy](figures/occupancy_distribution.png) và [chuỗi đại diện](figures/representative_time_series.png).

**Nhận xét:** đồ thị ở cấp detector hoặc station được quan sát; không thay thế bản đồ và biểu đồ chất lượng của 45 segment. Không dùng biểu đồ để chọn mô hình hoặc sinh đặc trưng.

## Đối chiếu tính tương thích

**Mục tiêu:** xác định có thể chuyển sang Lane Aggregation hay không.

**Cách thực hiện:** phân biệt yêu cầu thời gian, biến và yêu cầu không gian; chỉ ghi PASS tại phạm vi có bằng chứng.

| Tiêu chí | Bài báo | MnDOT đã xác minh | Trạng thái |
|---|---|---|---|
| Loại đường | Motorway | Freeway I-94 WB | PASS |
| Segment / station | 45 đoạn | 5 station quan sát, 0 segment được gán | FAIL |
| Thời gian | 30 ngày liên tiếp | Đủ 30 ngày cho 5 detector | PASS trong mẫu |
| Độ phân giải | 30 giây | 30 giây, cùng lưới | PASS trong mẫu |
| Liên tục không gian | 45 đoạn dọc SH1, ~30 km | Có thứ tự tương đối của 5 vị trí; chưa có topo lịch sử cho 45 station | FAIL |
| Volume | Có | Số xe/30 giây; 66 ô thiếu | PASS về biến |
| Occupancy | Có | %, có ô thiếu và ngoài miền | PASS về biến |
| Cấp làn | Có số đo qua các làn để gộp | Một làn quan sát mỗi station; chưa đủ các làn | FAIL |

**Kết quả và nhận xét:** dừng ở đánh giá dữ liệu. Phương án ưu tiên là bổ sung cấu hình station/làn đúng thời kỳ từ MnDOT/RTMC, rồi xác minh dữ liệu Counts và Occupancy của toàn bộ 45 station liên tiếp. Nếu không lấy được cấu hình cho tháng 04/2016, có thể đề xuất một cửa sổ 30 ngày khác **có metadata phù hợp**, nhưng chỉ đổi sau khi được xác nhận. Không giảm số segment.

## Chạy lại và nguồn gốc kết quả

Chạy từ thư mục dự án với Python có các gói trong [requirements.txt](requirements.txt):

```text
python MnDOT_Mayfly/scripts/assess_data_understanding.py
```

[Mã Python](../scripts/assess_data_understanding.py) chỉ đọc CSV và JSON gốc, lưu kết quả riêng trong cùng thư mục với báo cáo. [Cấu hình và manifest](dataset_config.json) ghi phạm vi, cửa sổ, trạng thái chưa chọn tuyến và checksum các tệp nguồn. Những quyền chọn mô hình, huấn luyện, gộp làn và xử lý dữ liệu không thuộc phạm vi đánh giá này.
