# Kiến thức hệ thống cho Trợ lý AI

Tài liệu này mô tả quy trình hiện tại. Số liệu của một nhóm, thí nghiệm hoặc lần dự báo cụ thể chỉ được lấy từ PostgreSQL sau khi kiểm tra quyền truy cập; các ví dụ trong tài liệu không phải kết quả thực nghiệm.

## Temporal Aggregation và Lag Features

Dữ liệu pNEUMA được tổng hợp theo từng phút và từng Recording Session. Với `measurement = line_crossings_per_minute`, biến đích là lượt xe vượt đoạn đếm A–B trong phút (xe/phút). Dữ liệu cũ không có measurement này dùng `vehicle_count`: số xe riêng biệt xuất hiện trong vùng trong phút (xe), không phải lượt qua đường đếm. Một `aggregation_id` có thể bao gồm nhiều Dataset trong cùng nhóm. Năm Lag Features dùng thứ tự `lag_1` là phút quan sát gần nhất đến `lag_5` là phút cách đó bốn phút. Cửa sổ không nối qua ranh giới Session hoặc thời điểm thiếu/trùng. Các horizon mục tiêu là +1, +3, +5 phút. Giá trị xe và outlier không bị tự ý sửa.

## Train/Test và thí nghiệm Random Forest

Split được lưu trước thí nghiệm. Quy trình Validation chính chia Train/Validation/Test theo thời gian, chọn cấu hình bằng Validation rồi huấn luyện lại trên Train + Validation trước Test cuối. Luồng Train/Test thủ công hoạt động riêng. Random Forest được huấn luyện riêng cho từng horizon. Persistence lấy `lag_1` của từng mẫu đánh giá. Historical Average là trung bình target tương ứng từ tập huấn luyện của bước đó: Train khi Validation; Train + Validation khi Test cuối; Train khi chạy Train/Test thủ công. Ba phương pháp được đánh giá trên cùng các mẫu của từng horizon, tạo chín bộ chỉ số. MAE là trung bình sai số tuyệt đối, MSE là trung bình sai số bình phương, RMSE là căn bậc hai của MSE. Khi so sánh thí nghiệm, cần cùng nguồn Aggregation, Split, chính sách đánh giá, horizon và tập Test thực tế.

## Dự báo thủ công

API dự báo hiện tại dùng một thí nghiệm đã hoàn thành và năm time bins liên tục mới nhất của từng Session được chọn. Nó tải ba mô hình Random Forest đã lưu và không huấn luyện lại. Một yêu cầu có thể tạo dự báo cho nhiều Session. `forecast_id` là UUID của lần dự báo; mỗi kết quả có `session_id`, horizon, thời điểm quan sát và thời điểm dự báo. Dữ liệu lưu theo UTC, API hiển thị thời gian theo Europe/Athens với offset phù hợp ngày ghi hình. Giá trị thực tế và sai số có thể chưa có; không được suy đoán chúng từ số dự báo. Nếu dự báo trên Session từng nằm trong Train, không coi đó là đánh giá độc lập.
