import '@fontsource/manrope/400.css'
import '@fontsource/manrope/500.css'
import '@fontsource/manrope/600.css'
import '@fontsource/manrope/700.css'
import '@fontsource/manrope/800.css'
import './styles.css'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AuthProvider, useAuth } from './auth'
import Layout, { Head } from './components/Layout'
import Login from './pages/Login'
import Orders from './pages/Orders'
import Stock from './pages/Stock'
import Trips from './pages/Trips'
import Fleet from './pages/Fleet'
import Driver from './pages/Driver'
import Documents from './pages/Documents'
import Clients from './pages/Clients'
import Contracts from './pages/Contracts'
import Settings from './pages/Settings'
import Overview from './pages/Overview'
import Forecast from './pages/Forecast'

const qc = new QueryClient({ defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: true } } })

function Guard({ children, driver = false }: { children: React.ReactNode; driver?: boolean }) {
  const { user, loading } = useAuth()
  if (loading) return <div className="spinner">Загрузка…</div>
  if (!user) return <Navigate to="/login" replace />
  // водитель работает только в своём интерфейсе, сотрудники офиса — в основном
  if (driver !== (user.role === 'driver')) return <Navigate to={user.role === 'driver' ? '/driver' : '/'} replace />
  return <>{children}</>
}

// неизвестный адрес внутри системы
function NotFound() {
  return <><Head title="Страница не найдена" /><div className="card">Такой страницы нет. Выберите раздел в меню слева.</div></>
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <QueryClientProvider client={qc}>
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/login" element={<Login />} />
            <Route path="/driver" element={<Guard driver><Driver /></Guard>} />
            <Route element={<Guard><Layout /></Guard>}>
              <Route index element={<Overview />} />
              <Route path="orders" element={<Orders />} />
              <Route path="stock" element={<Stock />} />
              <Route path="trips" element={<Trips />} />
              <Route path="fleet" element={<Fleet />} />
              <Route path="documents" element={<Documents />} />
              <Route path="contracts" element={<Contracts />} />
              <Route path="settings" element={<Settings />} />
              <Route path="forecast" element={<Forecast />} />
              <Route path="clients" element={<Clients />} />
              <Route path="*" element={<NotFound />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  </React.StrictMode>,
)
