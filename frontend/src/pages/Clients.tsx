import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, type ClientCard, type ClientRow, type ClientType } from '../api'
import { useAuth } from '../auth'
import { Head } from '../components/Layout'
import { dateRu, m3, num, plural, rub, STATUS } from '../format'
import { NewAddress, NewClient } from './NewOrder'

export const CLIENT_TYPE: Record<ClientType, string> = {
  road: 'Дорожная организация', construction: 'Строительная организация', concrete: 'Завод ЖБИ, бетонный узел',
  private: 'Частное лицо', other: 'Другое',
}
const TABS: (ClientType | '')[] = ['', 'road', 'construction', 'concrete', 'private']

export default function Clients() {
  const { user } = useAuth()
  const canEdit = user?.role === 'manager' || user?.role === 'admin'
  const [q, setQ] = useState('')
  const [tab, setTab] = useState<ClientType | ''>('')
  const [selId, setSelId] = useState<number | null>(null)
  const [creating, setCreating] = useState(false)
  const qc = useQueryClient()
  const list = useQuery({ queryKey: ['clients-summary'], queryFn: () => api.get<ClientRow[]>('/api/clients/summary') })
  const all = list.data ?? []
  const s = q.trim().toLowerCase()
  const shown = all.filter(c => (!tab || c.client_type === tab) && (!s || c.name.toLowerCase().includes(s) || (c.inn ?? '').startsWith(s)))
  const debt = all.reduce((a, c) => a + Number(c.debt), 0)

  return (
    <>
      <Head sub={`${plural(all.length, 'клиент', 'клиента', 'клиентов')}${debt ? ` · к оплате ${rub(debt)}` : ''}`} title="Клиенты">
        <input className="input" style={{ width: 260 }} placeholder="Поиск по названию или ИНН" value={q} onChange={e => setQ(e.target.value)} />
        {user?.role === 'manager' && <button className="btn btn-main" onClick={() => setCreating(true)}>Новый клиент +</button>}
      </Head>
      <div className="tabs">
        {TABS.map(t => <button key={t} className={`tab ${tab === t ? 'on' : ''}`} onClick={() => setTab(t)}>
          {t ? CLIENT_TYPE[t].split(',')[0] : 'Все'}<small>{t ? all.filter(c => c.client_type === t).length : all.length}</small></button>)}
      </div>
      <div className="row">
        <div className="card grow" style={{ padding: '10px 12px' }}>
          {list.isLoading ? <div className="spinner">Загрузка…</div> : shown.length ? (
            <table className="t">
              <thead><tr><th>Клиент</th><th>Тип</th><th>Заказано за год</th><th>Последний заказ</th><th>Договоры</th><th>К оплате</th></tr></thead>
              <tbody>{shown.map(c => (
                <tr key={c.id} className={`click ${selId === c.id ? 'sel' : ''}`} onClick={() => setSelId(c.id)}>
                  <td><b>{c.name}</b><div className="sub">{c.inn ? `ИНН ${c.inn}` : 'ИНН не указан'} · {plural(c.addresses_count, 'адрес', 'адреса', 'адресов')}</div></td>
                  <td className="small">{CLIENT_TYPE[c.client_type]}</td>
                  <td>{m3(c.volume_year_m3)}<div className="sub">{plural(c.orders_count, 'заказ', 'заказа', 'заказов')} всего</div></td>
                  <td>{dateRu(c.last_order)}</td>
                  <td>{c.active_contracts ? <span className="chip ok">{c.active_contracts} действ.</span> : <span className="muted">—</span>}</td>
                  <td style={{ whiteSpace: "nowrap" }}>{Number(c.debt) > 0 ? <b className="warn-t">{rub(c.debt)}</b> : <span className="muted">—</span>}</td>
                </tr>))}</tbody>
            </table>
          ) : <div className="spinner">Клиенты не найдены</div>}
        </div>
        {selId && <Card id={selId} canEdit={canEdit} />}
      </div>
      {creating && <NewClient onClose={() => setCreating(false)} onCreated={c => {
        setCreating(false); qc.invalidateQueries({ queryKey: ['clients-summary'] }); qc.invalidateQueries({ queryKey: ['clients'] }); setSelId(c.id)
      }} />}
    </>
  )
}

function Card({ id, canEdit }: { id: number; canEdit: boolean }) {
  const qc = useQueryClient()
  const nav = useNavigate()
  const { user } = useAuth()
  const card = useQuery({ queryKey: ['client', id], queryFn: () => api.get<ClientCard>(`/api/clients/${id}`) })
  const [edit, setEdit] = useState(false)
  const [addr, setAddr] = useState(false)
  const c = card.data
  if (!c) return <div className="card side-card"><div className="spinner">Загрузка…</div></div>
  const refresh = () => { qc.invalidateQueries({ queryKey: ['client', id] }); qc.invalidateQueries({ queryKey: ['clients-summary'] }); qc.invalidateQueries({ queryKey: ['clients'] }) }
  if (edit) return <EditForm c={c} onClose={() => setEdit(false)} onSaved={() => { setEdit(false); refresh() }} />
  return (
    <div className="card side-card">
      <div className="head"><h2 className="t">{c.name}</h2></div>
      <div className="muted small">{CLIENT_TYPE[c.client_type]}</div>
      <div className="kv"><span>ИНН / КПП</span><span>{c.inn ?? '—'}{c.kpp ? ` / ${c.kpp}` : ''}</span></div>
      <div className="kv"><span>Телефон</span><span>{c.phone ?? '—'}</span></div>
      {c.email && <div className="kv"><span>Почта</span><span>{c.email}</span></div>}
      <div className="kv"><span>Юридический адрес</span><span>{c.legal_address ?? '—'}</span></div>
      <div className="kv"><span>Заказано за 12 месяцев</span><span>{m3(c.volume_year_m3)}</span></div>
      {Number(c.debt) > 0 && <div className="alert warn">Не оплачено: {rub(c.debt)}</div>}
      {!c.legal_address && <div className="muted small">Юридический адрес нужен для счёта, УПД и договора.</div>}

      <h3 style={{ marginTop: 6 }}>Адреса доставки</h3>
      {c.addresses.length ? c.addresses.map(a => (
        <div key={a.id} className="kv"><span>{a.address}{a.heavy_restricted ? ' · ограничение массы' : ''}</span><span>{num(a.distance_km)} км</span></div>
      )) : <div className="muted small">Адресов нет — клиент забирает песок сам</div>}
      {canEdit && <button className="btn btn-light" onClick={() => setAddr(true)}>+ Адрес объекта</button>}

      {c.contracts.length > 0 && <>
        <h3 style={{ marginTop: 6 }}>Договоры</h3>
        {c.contracts.map(k => <div key={k.id} className="kv"><span>№ {k.number} · до {dateRu(k.date_to)}</span><span>{num(k.shipped_m3)} из {m3(k.volume_m3)}</span></div>)}
      </>}

      <h3 style={{ marginTop: 6 }}>Последние заказы</h3>
      {c.orders.length ? c.orders.map(o => (
        <div key={o.id} className="kv"><span>{o.number} · {dateRu(o.created)} · {m3(o.volume_m3)} {o.method === 'pickup' ? '· самовывоз' : ''}</span>
          <span className={`chip ${STATUS[o.status][1]}`}>{STATUS[o.status][0]}</span></div>
      )) : <div className="muted small">Заказов ещё не было</div>}
      <button className="btn btn-dark" onClick={() => nav('/orders')}>Все заказы</button>
      {canEdit && <button className="btn btn-light" onClick={() => setEdit(true)}>Изменить реквизиты</button>}
      {user?.role === 'manager' && <div className="muted small">Новый заказ для клиента — на экране «Заказы».</div>}
      {addr && <NewAddress client={c} onClose={() => setAddr(false)} onCreated={() => { setAddr(false); refresh() }} />}
    </div>
  )
}

function EditForm({ c, onClose, onSaved }: { c: ClientCard; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState({ name: c.name, inn: c.inn ?? '', kpp: c.kpp ?? '', client_type: c.client_type, phone: c.phone ?? '',
    email: c.email ?? '', legal_address: c.legal_address ?? '' })
  const [err, setErr] = useState('')
  const set = (k: keyof typeof f, v: string) => setF(p => ({ ...p, [k]: v }))
  const save = async () => {
    setErr('')
    try {
      await api.put(`/api/clients/${c.id}`, { ...f, inn: f.inn || null, kpp: f.kpp || null, phone: f.phone || null, email: f.email || null, legal_address: f.legal_address || null })
      onSaved()
    } catch (e) { setErr((e as Error).message) }
  }
  const input = (k: keyof typeof f, label: string, ph = '') => (
    <div className="field"><label>{label}</label><input className="input" placeholder={ph} value={f[k]} onChange={e => set(k, e.target.value)} /></div>)
  return (
    <div className="card side-card">
      <div className="head"><h2 className="t">Реквизиты клиента</h2><button className="btn btn-text" onClick={onClose}>Закрыть ✕</button></div>
      {input('name', 'Наименование')}
      <div className="grid2">{input('inn', 'ИНН', '10 или 12 цифр')}{input('kpp', 'КПП', '9 цифр')}</div>
      <div className="field"><label>Тип</label>
        <select className="input" value={f.client_type} onChange={e => set('client_type', e.target.value)}>
          {(Object.keys(CLIENT_TYPE) as ClientType[]).map(t => <option key={t} value={t}>{CLIENT_TYPE[t]}</option>)}
        </select></div>
      <div className="grid2">{input('phone', 'Телефон')}{input('email', 'Почта')}</div>
      {input('legal_address', 'Юридический адрес', 'для счёта, УПД и договора')}
      {err && <div className="alert err">{err}</div>}
      <button className="btn btn-main" disabled={f.name.trim().length < 2} onClick={save}>Сохранить</button>
    </div>
  )
}
