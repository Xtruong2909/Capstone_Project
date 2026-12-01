# Traffic Flow theo batch

## Traffic Flow và Vehicle Count

Luồng chuẩn bị mới dùng Traffic Flow: đếm các lượt xe thực sự vượt đoạn đếm hữu hạn A–B trong từng phút, cộng cả hai chiều. Đơn vị xe/phút. Vehicle Count là số track_id riêng biệt xuất hiện trong toàn vùng quan sát trong phút, đơn vị xe; đây là đại lượng khác. Chỉ gọi thí nghiệm là dự báo Traffic Flow khi context có measurement = line_crossings_per_minute. Thí nghiệm cũ dùng area_vehicle_count vẫn mô tả là số xe trong vùng; không đổi tên kết quả cũ thành kết quả lưu lượng.

## Đường đếm và session

Mỗi batch hiển thị sơ đồ tọa độ quỹ đạo từ dữ liệu của batch đó, không phải bản đồ đường phố. Đặt mặt cắt A–B phù hợp và giữ cùng tọa độ cho các phiên cùng quan sát mặt cắt đó. Đường đề xuất là ví dụ, không phải mặt cắt đã được xác nhận. Hai chiều là hai phía của đường có hướng A→B, không tự suy thành Bắc/Nam. Đếm từng lượt vượt hợp lệ, kể cả xe quay lại; không nối track_id giữa các session. Giới hạn khoảng trống 2 giây, vùng bỏ dao động ±0,5 m. Phút thiếu dữ liệu không quy thành 0. Phiên có đường ngoài phạm vi tọa độ phải chọn lại đường, không dùng như lưu lượng bằng 0.

## Vận tốc trung bình qua mặt cắt

Trường speed của pNEUMA đã có đơn vị km/h. Nội suy speed tại giao cắt từ hai điểm hợp lệ, rồi lấy trung bình theo lượt xe. Không nhân thêm 3,6 và không thay bằng avg_speed của cả quỹ đạo. Thiếu vận tốc không làm mất lượt đếm, nhưng lượt đó không đóng góp vào mẫu vận tốc. Trung bình vận tốc cả phiên dùng trọng số số lượt có vận tốc hợp lệ trong từng phút.

## Từ Traffic Flow đến Train Validation Test

Sau khi chốt A–B, máy chủ tính và lưu Traffic Flow cho các phiên của batch. Chỉ phút đủ dữ liệu được dùng tạo năm lag và mục tiêu +1, +3, +5 phút; không nối cửa sổ qua khoảng trống hoặc ranh giới phiên. Quy trình chính chia nguyên ngày theo thời gian 50% Train, 25% Validation, 25% Test. So sánh các cấu hình trên Validation bằng RMSE trung bình ba horizon, phá hòa bằng MAE trung bình rồi thứ tự cấu hình, dùng số chưa làm tròn. Sau đó refit Train + Validation và đánh giá Test. Bộ cấu hình thực tế phải đọc từ validation_study, không mặc định cấu hình thắng hoặc luôn có 15 cấu hình. max_features = 1 kiểu số nguyên nghĩa là một đặc trưng mỗi lần chia; 1.0 kiểu số thực nghĩa là toàn bộ đặc trưng.

## Đọc kết quả dự báo

Đánh giá độ chính xác Random Forest bằng MAE/RMSE trên Test, so với Persistence và Historical Average ở cùng mẫu và cùng horizon. Không có cấu hình bảo đảm Random Forest luôn có sai số thấp nhất. Historical Average khi validation chỉ học từ Train; khi Test cuối học từ Train + Validation. So sánh +1, +3 và +5 phút trên các kết quả thật; không khẳng định sai số luôn tăng theo horizon nếu bảng chưa cho thấy điều đó. Không tự gán số thứ tự câu hỏi nghiên cứu khi chưa có nội dung báo cáo trong context.

## Trung bình 10 batch và chỉ số gộp

Nếu báo cáo lấy trung bình đều 10 batch: cộng 10 MAE rồi chia 10; làm tương tự với 10 RMSE, riêng theo mô hình và horizon. Đây là macro average, không phải RMSE của toàn bộ dự đoán gộp. Khi gộp tất cả dự đoán: MAE = tổng(n_b × MAE_b) / tổng n_b; RMSE = căn[tổng(n_b × RMSE_b²) / tổng n_b]. Chưa đủ kết quả 10 batch thì nêu số batch có dữ liệu, không tự điền batch còn thiếu bằng 0.
