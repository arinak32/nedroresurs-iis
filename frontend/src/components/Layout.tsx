import { useQuery } from '@tanstack/react-query'
import { Link, NavLink, Outlet } from 'react-router-dom'
import { api, type Role, type Sidebar } from '../api'
import { useAuth } from '../auth'
import { initials, num, ROLE_RU } from '../format'

// пункты меню и роли, которым они доступны (таблица 2.1)
export const MENU: { to: string; label: string; ico: string; roles: Role[] }[] = [
  { to: '/', label: 'Обзор', ico: '⌂', roles: ['director', 'manager', 'accountant', 'admin'] },
  { to: '/orders', label: 'Заказы', ico: '≡', roles: ['director', 'manager', 'accountant', 'lawyer', 'admin'] },
  { to: '/clients', label: 'Клиенты', ico: '◎', roles: ['director', 'manager', 'accountant', 'lawyer', 'admin'] },
  { to: '/stock', label: 'Добыча и остатки', ico: '▲', roles: ['director', 'manager', 'accountant', 'admin'] },
  { to: '/trips', label: 'Рейсы', ico: '➜', roles: ['director', 'manager', 'mechanic', 'admin'] },
  { to: '/fleet', label: 'Техника', ico: '▣', roles: ['director', 'manager', 'mechanic', 'admin'] },
  { to: '/contracts', label: 'Договоры', ico: '§', roles: ['director', 'manager', 'accountant', 'lawyer', 'admin'] },
  { to: '/documents', label: 'Документы', ico: '▤', roles: ['director', 'manager', 'accountant', 'lawyer', 'admin'] },
  { to: '/forecast', label: 'Прогноз', ico: '∿', roles: ['director', 'manager', 'admin'] },
  { to: '/settings', label: 'Настройки', ico: '⚑', roles: ['admin'] },
]

export function Logo() {
  return (
    <div className="logo">
      <img src="/logo.svg" width={40} height={40} alt="" />
      <div><b>Недроресурс</b><span>ПЕСОК · КАРЬЕРЫ · ДОСТАВКА</span></div>
    </div>
  )
}

const greeting = () => { const h = new Date().getHours(); return h < 5 ? 'Доброй ночи' : h < 12 ? 'Доброе утро' : h < 18 ? 'Добрый день' : 'Добрый вечер' }

export default function Layout() {
  const { user, logout } = useAuth()
  const side = useQuery({ queryKey: ['sidebar'], queryFn: () => api.get<Sidebar>('/api/dashboard/sidebar'), refetchInterval: 30000, enabled: !!user })
  if (!user) return null
  const badge: Record<string, number | undefined> = { '/orders': side.data?.badges.orders, '/fleet': side.data?.badges.fleet }
  const t = side.data?.today
  const showToday = ['director', 'manager', 'admin'].includes(user.role)
  return (
    <div className="shell">
      <aside className="side">
        <Logo />
        <div className="me">
          <div className="avatar">{initials(user.full_name)}</div>
          <div className="role">{greeting()}, {ROLE_RU[user.role].toLowerCase()}</div>
          <div className="name">{user.full_name}</div>
        </div>
        <nav className="menu">
          {MENU.filter(m => m.roles.includes(user.role)).map(m => (
            <NavLink key={m.to} to={m.to} end={m.to === '/'}><span className="ico">{m.ico}</span>{m.label}{!!badge[m.to] && <span className="badge">{badge[m.to]}</span>}</NavLink>
          ))}
        </nav>
        {showToday && t && (
          <div className="today-card">
            <div className="h">Сегодня <Link to="/trips">Рейсы →</Link></div>
            <div className="r">Рейсов выполнено<b>{t.delivered}{t.trips_total ? ` из ${t.trips_total}` : ''}</b></div>
            <div className="r">Пробег<b>{num(t.km)} км</b></div>
            <div className="r">Вывезено<b>{num(t.shipped_m3)} м³</b></div>
            {user.role === 'manager' && <Link className="btn" to="/orders?new=1">Новый заказ +</Link>}
          </div>
        )}
        <button className="logout" onClick={logout}>Выйти</button>
      </aside>
      <main className="main"><Outlet /></main>
    </div>
  )
}

export function Head({ sub, title, children }: { sub?: string; title: string; children?: React.ReactNode }) {
  return (
    <div className="head">
      <div className="t">{sub && <div className="sub">{sub}</div>}<h1>{title}</h1></div>
      {children}
    </div>
  )
}
