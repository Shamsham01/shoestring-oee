import { NavLink } from 'react-router-dom'
import { LogoMark } from './icons'

export default function Wordmark() {
  return (
    <NavLink to="/" end className="ss-wordmark">
      <LogoMark />
      Shoestring OEE
    </NavLink>
  )
}
