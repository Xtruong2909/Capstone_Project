import { BookOpen, ChevronDown } from 'lucide-react'
import './EdaMethods.css'

const references = {
  1: [['NIST · Exploratory Data Analysis', 'https://www.itl.nist.gov/div898/handbook/eda/eda.htm']],
  2: [['Harvard · Numerical Summaries', 'https://rafalab.dfci.harvard.edu/dsbook-part-2/summaries/numerical-summaries.html']],
  3: [['SciPy · Pearson', 'https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.pearsonr.html'],
    ['SciPy · Spearman', 'https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.spearmanr.html']],
  4: [['NIST · Exploratory Data Analysis', 'https://www.itl.nist.gov/div898/handbook/eda/eda.htm']],
  5: [['NIST · Box Plot and IQR fences', 'https://www.itl.nist.gov/div898/handbook/eda/section3/boxplot.htm'],
    ['Harvard · Numerical Summaries', 'https://rafalab.dfci.harvard.edu/dsbook-part-2/summaries/numerical-summaries.html']],
  6: [['FHWA · Traffic Flow Theory', 'https://www.fhwa.dot.gov/publications/research/operations/tft/chap2.pdf']],
}

function Formula({ title, formula, symbols, example, text }) {
  return <article className="eda-methods__formula">
    <h4>{title}</h4>
    <code>{formula}</code>
    <p>{symbols}</p>
    <div className="eda-methods__example">
      <strong>{text('From this result', 'Thay số từ kết quả')}</strong>
      <span>{example ?? text('Not enough data to substitute.', 'Chưa đủ dữ liệu để thay số.')}</span>
    </div>
  </article>
}

export default function EdaMethods({ step, items, text }) {
  return <details className="eda-methods">
    <summary><BookOpen size={17} aria-hidden="true" />
      <span>{text('Calculation guide and references', 'Cách tính và nguồn tham khảo')}</span>
      <ChevronDown className="eda-methods__chevron" size={16} aria-hidden="true" />
    </summary>
    <div className="eda-methods__body">
      <div className="eda-methods__grid">{items.map(([title, formula, symbols, example]) =>
        <Formula key={title} {...{ title, formula, symbols, example, text }} />)}</div>
      <footer>
        <strong>{text('References', 'Nguồn tham khảo')}</strong>
        {references[step].map(([label, url]) => <a key={url} href={url} target="_blank" rel="noreferrer">{label}</a>)}
        {step === 4 && <small>{text('The gap rule and multiplier are defined by this system, not by NIST.',
          'Quy tắc phát hiện khoảng trống và hệ số ngưỡng do hệ thống quy định, không phải ngưỡng của NIST.')}</small>}
      </footer>
    </div>
  </details>
}
