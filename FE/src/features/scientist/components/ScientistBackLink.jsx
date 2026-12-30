import { ArrowLeft } from 'lucide-react'
import { Link } from 'react-router-dom'

export default function ScientistBackLink({ children, to, state }) {
  return <Link className="sci-back" to={to} state={state}>
    <span className="sci-back__icon" aria-hidden="true"><ArrowLeft size={16} /></span>
    <span>{children}</span>
  </Link>
}
