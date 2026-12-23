export default function ExperimentEvaluationGuide() {
  return <details className="sci-evaluation-guide" open>
    <summary>Công thức MAE &amp; RMSE</summary>
    <p className="sci-evaluation-guide__intro">Áp dụng riêng cho từng mô hình và mốc +1, +3, +5 phút, trên cùng các mẫu đánh giá.</p>
    <div className="sci-evaluation-guide__grid">
      <article>
        <h4>MAE · Sai số tuyệt đối trung bình</h4>
        <p className="sci-evaluation-guide__formula">MAE = (1/n) × ∑ |y<sub>i</sub> − ŷ<sub>i</sub>|</p>
        <p>Lấy trị tuyệt đối của từng sai số, cộng lại rồi chia cho số mẫu. Cho biết dự báo lệch trung bình bao nhiêu xe/phút.</p>
      </article>
      <article>
        <h4>RMSE · Căn sai số bình phương trung bình</h4>
        <p className="sci-evaluation-guide__formula">RMSE = √[(1/n) × ∑ (y<sub>i</sub> − ŷ<sub>i</sub>)²]</p>
        <p>Bình phương từng sai số, lấy trung bình rồi căn bậc hai. Nhạy hơn với những dự báo lệch nhiều.</p>
      </article>
    </div>
    <p className="sci-evaluation-guide__note">MAE và RMSE đều có đơn vị xe/phút; càng thấp càng tốt. Cả Random Forest và hai baseline dùng cùng công thức. Chỉ số được tính từ giá trị gốc, trước khi làm tròn hiển thị 2 chữ số.</p>
  </details>
}
