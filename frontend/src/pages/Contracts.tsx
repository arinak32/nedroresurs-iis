import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Fragment, useEffect, useState } from 'react'
import { api, openFile, type Quote, type Client, type Contract, type ContractStatus, type License, type Product, type Quarry } from '../api'
import { useAuth } from '../auth'
import { Head } from '../components/Layout'
import { dateRu, m3, num, plural, rub } from '../format'
import { NewAddress } from './NewOrder'

export const C_STATUS: Record<ContractStatus, [string, string]> = {
  active: ['Действует', 'ok'], expiring: ['Истекает', 'warn'], finished: ['Исполнен', 'info'], not_started: ['Не начат', 'sand'],
}
const TABS: (ContractStatus | '')[] = ['', 'active', 'expiring', 'finished']
const pct = (c: Contract) => Math.min(100, Math.round(Number(c.shipped_m3) / Number(c.volume_m3) * 100))

export default function Contracts() {
  const { user } = useAuth()
  const canEdit = user?.role === 'lawyer' || user?.role === 'admin'
  const [tab, setTab] = useState<ContractStatus | ''>('')
  const [selId, setSelId] = useState<number | null>(null)
  const [edit, setEdit] = useState<Contract | 'new' | null>(null)
  const list = useQuery({ queryKey: ['contracts'], queryFn: () => api.get<Contract[]>('/api/contracts'), refetchInterval: 60000 })
  const lic = useQuery({ queryKey: ['licenses'], queryFn: () => api.get<License[]>('/api/licenses') })
  const all = list.data ?? []
  const shown = all.filter(c => !tab || c.status === tab)
  const sel = all.find(c => c.id === selId)
  const licWarn = (lic.data ?? []).filter(l => l.status !== 'ok')

  return (
    <>
      <Head sub={`${plural(all.filter(c => c.status === 'active' || c.status === 'expiring').length, 'действующий договор', 'действующих договора', 'действующих договоров')}`} title="Договоры">
        {canEdit && <button className="btn btn-main" onClick={() => setEdit('new')}>Новый договор +</button>}
      </Head>
      {licWarn.map(l => <div key={l.id} className={`alert ${l.status === 'expired' ? 'err' : 'warn'}`}>
        Лицензия {l.number} ({l.quarry_names.join(', ')}) {l.status === 'expired' ? `истекла ${dateRu(l.valid_to)}` : `действует до ${dateRu(l.valid_to)} — осталось ${plural(l.days_left, 'день', 'дня', 'дней')}`}. Подготовьте документы на продление.</div>)}
      <div className="tabs">
        {TABS.map(s => <button key={s} className={`tab ${tab === s ? 'on' : ''}`} onClick={() => setTab(s)}>{s ? C_STATUS[s][0] : 'Все'}<small>{s ? all.filter(c => c.status === s).length : all.length}</small></button>)}
      </div>
      <div className="row">
        <div className="grow" style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
          <div className="card" style={{ padding: '10px 12px' }}>
            {list.isLoading ? <div className="spinner">Загрузка…</div> : shown.length ? (
              <table className="t">
                <thead><tr><th>Договор</th><th>Клиент</th><th>Вид песка</th><th style={{ width: 200 }}>Вывезено</th><th>Срок</th><th>Статус</th></tr></thead>
                <tbody>{shown.map(c => (
                  <tr key={c.id} className={`click ${selId === c.id ? 'sel' : ''}`} onClick={() => setSelId(c.id)}>
                    <td><b>№ {c.number}</b><div className="sub">{c.procurement_no ? `закупка № ${c.procurement_no}` : c.signed_date ? `от ${dateRu(c.signed_date)}` : ''}</div></td>
                    <td>{c.client_name}</td><td>{c.product_name}</td>
                    <td><div className="small">{num(c.shipped_m3)} из {m3(c.volume_m3)}</div><div className="bar"><div style={{ width: `${pct(c)}%` }} /></div></td>
                    <td>до {dateRu(c.date_to)}{c.status === 'expiring' && <div className="sub warn-t">{plural(c.days_left, 'день', 'дня', 'дней')}</div>}</td>
                    <td><span className={`chip ${C_STATUS[c.status][1]}`}>{C_STATUS[c.status][0]}</span></td>
                  </tr>))}</tbody>
              </table>
            ) : <div className="spinner">Договоров нет{canEdit ? ' — добавьте первый кнопкой «Новый договор»' : ''}</div>}
          </div>
          <Licenses data={lic.data ?? []} canEdit={canEdit} />
        </div>
        {sel && !edit && <Card c={sel} canEdit={canEdit} onEdit={() => setEdit(sel)} />}
      </div>
      {edit && <ContractForm c={edit === 'new' ? null : edit} onClose={() => setEdit(null)} onSaved={c => { setEdit(null); setSelId(c.id) }} />}
    </>
  )
}

function Card({ c, canEdit, onEdit }: { c: Contract; canEdit: boolean; onEdit: () => void }) {
  const [err, setErr] = useState('')
  const left = Number(c.volume_m3) - Number(c.shipped_m3)
  return (
    <div className="card side-card">
      <div className="head"><h2 className="t">Договор № {c.number}</h2><span className={`chip ${C_STATUS[c.status][1]}`}>{C_STATUS[c.status][0]}</span></div>
      <div className="muted small">{c.client_name}{c.signed_date ? ` · подписан ${dateRu(c.signed_date)}` : ''}</div>
      <div className="subform">
        <div className="kv"><span>Вывезено</span><span>{m3(c.shipped_m3)} из {m3(c.volume_m3)}</span></div>
        <div className="bar"><div style={{ width: `${pct(c)}%` }} /></div>
        <div className="kv"><span>Осталось</span><span>{m3(Math.max(0, left))}</span></div>
      </div>
      <div className="kv"><span>Вид песка</span><span>{c.product_name}</span></div>
      <div className="kv"><span>Цена за 1 м³</span><span>{rub(c.price_m3)}</span></div>
      <div className="kv"><span>Сумма договора</span><span>{rub(c.amount)}</span></div>
      <div className="kv"><span>Срок поставки</span><span>{dateRu(c.date_from)} — {dateRu(c.date_to)}</span></div>
      <div className="kv"><span>Получение</span><span>{c.method === 'delivery' ? 'Доставка' : 'Самовывоз'}</span></div>
      {c.address && <div className="kv"><span>Адрес</span><span>{c.address}</span></div>}
      {c.procurement_no && <div className="kv"><span>Закупка</span><span>№ {c.procurement_no}</span></div>}
      {c.payment_terms && <div className="muted small">Оплата: {c.payment_terms}</div>}
      {c.status === 'expiring' && left > 0 && <div className="alert warn">До окончания {plural(c.days_left, 'день', 'дня', 'дней')}, не вывезено {m3(left)}. Свяжитесь с клиентом или подготовьте допсоглашение о продлении.</div>}
      <button className="btn btn-dark" onClick={() => openFile(`/api/contracts/${c.id}/pdf`).catch(e => setErr(e.message))}>Печатная форма договора</button>
      {canEdit && <button className="btn btn-light" onClick={onEdit}>Изменить условия</button>}
      {err && <div className="alert err">{err}</div>}
    </div>
  )
}

function ContractForm({ c, onClose, onSaved }: { c: Contract | null; onClose: () => void; onSaved: (c: Contract) => void }) {
  const qc = useQueryClient()
  const clients = useQuery({ queryKey: ['clients'], queryFn: () => api.get<Client[]>('/api/clients') })
  const products = useQuery({ queryKey: ['products'], queryFn: () => api.get<Product[]>('/api/products') })
  const today = new Date().toISOString().slice(0, 10)
  const [f, setF] = useState({
    client_id: c?.client_id ?? 0, product_id: c?.product_id ?? 1, number: c?.number ?? '', volume_m3: c?.volume_m3 ?? '',
    price_m3: c?.price_m3 ?? '', date_from: c?.date_from ?? today, date_to: c?.date_to ?? '', signed_date: c?.signed_date ?? today,
    procurement_no: c?.procurement_no ?? '', method: c?.method ?? 'delivery', address_id: c?.address_id ?? 0, payment_terms: c?.payment_terms ?? '',
  })
  const [err, setErr] = useState('')
  const set = (k: keyof typeof f, v: unknown) => setF(p => ({ ...p, [k]: v }))
  const client = clients.data?.find(x => x.id === f.client_id)
  // цена по тарифу: песок + доставка до адреса (как в заказе); юрист может вписать договорную цену вручную
  const [tariff, setTariff] = useState<Quote | null>(null)
  const [manual, setManual] = useState(!!c)
  const [newAddr, setNewAddr] = useState(false)
  useEffect(() => {
    setTariff(null)
    if (!f.product_id || (f.method === 'delivery' && !f.address_id)) return
    const t = setTimeout(() => {
      api.get<Quote>('/api/orders/quote', { product_id: f.product_id, volume_m3: Number(f.volume_m3) || 30, method: f.method,
        address_id: f.method === 'delivery' ? f.address_id : undefined })
        .then(q => { setTariff(q); if (!manual) setF(p => ({ ...p, price_m3: String(Number(q.unit_total)) })) }).catch(() => {})
    }, 250)
    return () => clearTimeout(t)
  }, [f.product_id, f.method, f.address_id, manual])
  const total = Number(f.volume_m3) * Number(f.price_m3)

  const save = async () => {
    setErr('')
    try {
      const body = { ...f, volume_m3: Number(f.volume_m3), price_m3: Number(f.price_m3), signed_date: f.signed_date || null,
        procurement_no: f.procurement_no || null, payment_terms: f.payment_terms || null, address_id: f.method === 'delivery' ? f.address_id || null : null }
      const r = c ? await api.put<Contract>(`/api/contracts/${c.id}`, body) : await api.post<Contract>('/api/contracts', body)
      qc.invalidateQueries({ queryKey: ['contracts'] })
      onSaved(r)
    } catch (e) { setErr((e as Error).message) }
  }

  return (
    <div className="overlay" onClick={onClose}>
      <div className="modal" onClick={e => e.stopPropagation()}>
        <div className="head"><h2 className="t">{c ? `Договор № ${c.number}` : 'Новый договор'}</h2><button className="btn btn-text" onClick={onClose}>Закрыть ✕</button></div>
        <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div className="grid2">
            <div className="field"><label>Номер договора</label><input className="input" value={f.number} onChange={e => set('number', e.target.value)} /></div>
            <div className="field"><label>Дата подписания</label><input className="input" type="date" value={f.signed_date} onChange={e => set('signed_date', e.target.value)} /></div>
          </div>
          <div className="field"><label>Покупатель</label>
            <select className="input" value={f.client_id} onChange={e => { set('client_id', Number(e.target.value)); set('address_id', clients.data?.find(x => x.id === Number(e.target.value))?.addresses[0]?.id ?? 0) }}>
              <option value={0}>Выберите клиента</option>
              {clients.data?.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}
            </select></div>
          <div className="grid3">
            <div className="field"><label>Вид песка</label>
              <select className="input" value={f.product_id} onChange={e => set('product_id', Number(e.target.value))}>
                {products.data?.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select></div>
            <div className="field"><label>Объём, м³</label><input className="input" type="number" value={f.volume_m3} onChange={e => set('volume_m3', e.target.value)} /></div>
            <div className="field"><label>Цена за 1 м³ с НДС, ₽</label><input className="input" type="number" value={f.price_m3} onChange={e => { setManual(true); set('price_m3', e.target.value) }} /></div>
          </div>
          <div className="grid3">
            <div className="field"><label>Поставка с</label><input className="input" type="date" value={f.date_from} onChange={e => set('date_from', e.target.value)} /></div>
            <div className="field"><label>Поставка по</label><input className="input" type="date" value={f.date_to} onChange={e => set('date_to', e.target.value)} /></div>
            <div className="field"><label>Номер закупки (если есть)</label><input className="input" value={f.procurement_no} onChange={e => set('procurement_no', e.target.value)} /></div>
          </div>
          <div className="tabs">
            {(['delivery', 'pickup'] as const).map(m => <button key={m} className={`tab ${f.method === m ? 'on' : ''}`} onClick={() => set('method', m)}>{m === 'delivery' ? 'Доставка (цена включает доставку)' : 'Самовывоз'}</button>)}
          </div>
          {f.method === 'delivery' && <div className="field"><label>Адрес доставки</label>
            <div style={{ display: 'flex', gap: 8 }}>
              <select className="input" value={f.address_id} disabled={!client} onChange={e => set('address_id', Number(e.target.value))}>
                {!client && <option value={0}>Сначала выберите клиента</option>}
                {client && !client.addresses.length && <option value={0}>Адресов нет — добавьте</option>}
                {client?.addresses.map(a => <option key={a.id} value={a.id}>{a.address} · {num(a.distance_km)} км</option>)}
              </select>
              {client && <button className="btn btn-light" style={{ whiteSpace: 'nowrap' }} onClick={() => setNewAddr(true)}>+ Адрес</button>}
            </div></div>}
          {newAddr && client && <NewAddress client={client} onClose={() => setNewAddr(false)} onCreated={a => { set('address_id', a.id); setNewAddr(false) }} />}
          <div className="field"><label>Порядок оплаты (пункт 3.2 договора; пусто — оплата по счёту в течение 5 банковских дней)</label>
            <textarea className="input" rows={2} value={f.payment_terms} onChange={e => set('payment_terms', e.target.value)} /></div>
          {tariff && <div className="subform small" style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
            <div className="grow">По тарифу: песок {rub(tariff.price_m3)}{f.method === 'delivery' ? ` + доставка ${rub(tariff.delivery_m3)} (${num(Number(tariff.distance_km) * 2)} км туда и обратно)` : ', самовывоз'} = <b>{rub(tariff.unit_total)}</b> за 1 м³
              {manual && Number(f.price_m3) !== Number(tariff.unit_total) && <span className="muted"> · в договоре своя цена</span>}</div>
            {manual && Number(f.price_m3) !== Number(tariff.unit_total) && <button className="btn btn-text" onClick={() => setManual(false)}>Взять по тарифу</button>}
          </div>}
          {total > 0 && <div className="kv"><span>Сумма договора</span><span className="num-l" style={{ fontSize: 22 }}>{rub(total)}</span></div>}
          {err && <div className="alert err">{err}</div>}
          <div className="grid2"><button className="btn btn-light" onClick={onClose}>Отмена</button>
            <button className="btn btn-main" disabled={!f.client_id || !f.number || !f.volume_m3 || !f.price_m3 || !f.date_to} onClick={save}>Сохранить</button></div>
        </div>
      </div>
    </div>
  )
}

const OB: Record<string, [string, string]> = { done: ['Выполнено', 'ok'], overdue: ['Просрочено', 'err'], soon: ['Скоро срок', 'warn'], planned: ['Запланировано', 'sand'] }
type LicForm = { id: number | null; quarry_ids: number[]; number: string; valid_to: string; kind: 'geology' | 'mining'; area_name: string; location: string; resources_m3: string; registered_on: string }

function Licenses({ data, canEdit }: { data: License[]; canEdit: boolean }) {
  const qc = useQueryClient()
  const quarries = useQuery({ queryKey: ['quarries'], queryFn: () => api.get<Quarry[]>('/api/quarries') })
  const [ed, setEd] = useState<LicForm | null>(null)
  const [open, setOpen] = useState<number | null>(null)
  const [newOb, setNewOb] = useState({ title: '', due_date: '' })
  const [err, setErr] = useState('')
  const run = async (fn: () => Promise<unknown>) => { setErr(''); try { await fn(); qc.invalidateQueries({ queryKey: ['licenses'] }); qc.invalidateQueries({ queryKey: ['dashboard'] }) } catch (e) { setErr((e as Error).message) } }
  const save = () => run(async () => {
    const body = { quarry_ids: ed!.quarry_ids, number: ed!.number, valid_to: ed!.valid_to, kind: ed!.kind, area_name: ed!.area_name || null,
      location: ed!.location || null, resources_m3: ed!.resources_m3 ? Number(ed!.resources_m3) : null, registered_on: ed!.registered_on || null }
    if (ed!.id) await api.put(`/api/licenses/${ed!.id}`, body); else await api.post('/api/licenses', body)
    setEd(null)
  })
  const next = (l: License) => l.obligations.find(o => !o.done_on)
  return (
    <div className="card">
      <div className="head"><h3 className="t">Лицензии на пользование недрами</h3>
        {canEdit && <button className="btn btn-text" onClick={() => setEd({ id: null, quarry_ids: [], number: '', valid_to: '', kind: 'mining', area_name: '', location: '', resources_m3: '', registered_on: '' })}>Добавить +</button>}</div>
      <table className="t" style={{ marginTop: 8 }}>
        <thead><tr><th>Карьеры</th><th>Лицензия</th><th>Участок</th><th>Ресурсы</th><th>Действует до</th><th>Ближайший срок</th><th>Статус</th></tr></thead>
        <tbody>{data.map(l => { const n = next(l); return (<Fragment key={l.id}>
          <tr className={`click ${open === l.id ? 'sel' : ''}`} onClick={() => setOpen(open === l.id ? null : l.id)}>
            <td style={{ whiteSpace: 'nowrap' }}>{l.quarry_names.map(n => <div key={n}>{n}</div>)}</td>
            <td><b style={{ whiteSpace: 'nowrap' }}>{l.number}</b><div className="sub">{l.kind_ru}</div></td>
            <td>{l.area_name ? `«${l.area_name}»` : '—'}<div className="sub">{l.location}</div></td>
            <td style={{ whiteSpace: 'nowrap' }}>{l.resources_m3 ? m3(l.resources_m3) : '—'}</td>
            <td>{dateRu(l.valid_to)}</td>
            <td>{n ? <><span className={OB[n.status][1] === 'err' ? 'warn-t' : ''}>{dateRu(n.due_date)}</span><div className="sub">{n.title}</div></> : '—'}</td>
            <td><span className={`chip ${l.status === 'ok' ? 'ok' : l.status === 'warn' ? 'warn' : 'err'}`}>{l.status === 'ok' ? 'Действует' : l.status === 'warn' ? plural(l.days_left, 'день', 'дня', 'дней') : 'Истекла'}</span></td>
          </tr>
          {open === l.id && <tr><td colSpan={7}>
            <div className="subform">
              <div className="head"><h3 className="t">Обязательства по лицензии {l.number}</h3>
                {canEdit && <button className="btn btn-text" onClick={e => { e.stopPropagation(); setEd({ id: l.id, quarry_ids: l.quarry_ids, number: l.number, valid_to: l.valid_to, kind: l.kind, area_name: l.area_name ?? '', location: l.location ?? '', resources_m3: l.resources_m3 ? String(Number(l.resources_m3)) : '', registered_on: l.registered_on ?? '' }) }}>Изменить лицензию</button>}</div>
              {l.registered_on && <div className="muted small">Зарегистрирована {dateRu(l.registered_on)} · сроки рассчитаны по условиям пользования недрами</div>}
              <table className="t">
                <tbody>{l.obligations.map(o => (
                  <tr key={o.id}><td style={{ width: 110 }}>{dateRu(o.due_date)}</td><td>{o.title}</td>
                    <td style={{ width: 140 }}><span className={`chip ${OB[o.status][1]}`}>{o.status === 'soon' ? `через ${plural(o.days_left, 'день', 'дня', 'дней')}` : OB[o.status][0]}</span></td>
                    {canEdit && <td style={{ width: 120 }}><button className="btn btn-text" onClick={() => run(() => api.post(`/api/obligations/${o.id}/done`, {}))}>{o.done_on ? 'Снять отметку' : 'Выполнено'}</button></td>}</tr>))}</tbody>
              </table>
              {canEdit && <div className="grid3" style={{ alignItems: 'end' }}>
                <div className="field" style={{ gridColumn: 'span 2' }}><label>Новое обязательство</label><input className="input" value={newOb.title} placeholder="Например: согласовать план горных работ" onChange={e => setNewOb({ ...newOb, title: e.target.value })} /></div>
                <div style={{ display: 'flex', gap: 8 }}>
                  <input className="input" type="date" value={newOb.due_date} onChange={e => setNewOb({ ...newOb, due_date: e.target.value })} />
                  <button className="btn btn-main" disabled={newOb.title.length < 3 || !newOb.due_date} onClick={() => run(async () => { await api.post(`/api/licenses/${l.id}/obligations`, newOb); setNewOb({ title: '', due_date: '' }) })}>+</button>
                </div>
              </div>}
            </div>
          </td></tr>}
        </Fragment>) })}</tbody>
      </table>
      {ed && <div className="subform" style={{ marginTop: 10 }}>
        <h3>{ed.id ? `Лицензия ${ed.number}` : 'Новая лицензия'}</h3>
        <div className="grid3">
          <div className="field"><label>Карьеры на участке</label>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px 14px', paddingTop: 8 }}>
              {quarries.data?.map(q => <label key={q.id} style={{ display: 'flex', gap: 6, alignItems: 'center', whiteSpace: 'nowrap' }}>
                <input type="checkbox" checked={ed.quarry_ids.includes(q.id)} onChange={e => setEd({ ...ed, quarry_ids: e.target.checked ? [...ed.quarry_ids, q.id] : ed.quarry_ids.filter(x => x !== q.id) })} />{q.name}</label>)}
            </div></div>
          <div className="field"><label>Номер (серия, номер, тип)</label><input className="input" value={ed.number} placeholder="БРН 034753 ТП" onChange={e => setEd({ ...ed, number: e.target.value })} /></div>
          <div className="field"><label>Вид пользования</label><select className="input" value={ed.kind} onChange={e => setEd({ ...ed, kind: e.target.value as LicForm['kind'] })}>
            <option value="geology">Геологическое изучение (ТП)</option><option value="mining">Разведка и добыча (ТЭ)</option></select></div>
        </div>
        <div className="grid3">
          <div className="field"><label>Участок недр</label><input className="input" value={ed.area_name} onChange={e => setEd({ ...ed, area_name: e.target.value })} /></div>
          <div className="field" style={{ gridColumn: 'span 2' }}><label>Расположение</label><input className="input" value={ed.location} onChange={e => setEd({ ...ed, location: e.target.value })} /></div>
        </div>
        <div className="grid3">
          <div className="field"><label>Ресурсы песка, м³</label><input className="input" type="number" value={ed.resources_m3} onChange={e => setEd({ ...ed, resources_m3: e.target.value })} /></div>
          <div className="field"><label>Дата регистрации</label><input className="input" type="date" value={ed.registered_on} onChange={e => setEd({ ...ed, registered_on: e.target.value })} /></div>
          <div className="field"><label>Действует до</label><input className="input" type="date" value={ed.valid_to} onChange={e => setEd({ ...ed, valid_to: e.target.value })} /></div>
        </div>
        {!ed.id && <div className="muted small">Сроки обязательств — проект, экспертиза, рекультивация, ежегодные отчёты — будут рассчитаны автоматически от даты регистрации</div>}
        {err && <div className="alert err">{err}</div>}
        <div className="grid2"><button className="btn btn-light" onClick={() => setEd(null)}>Отмена</button>
          <button className="btn btn-main" disabled={!ed.number || !ed.valid_to || !ed.quarry_ids.length} onClick={save}>Сохранить</button></div>
      </div>}
      {err && !ed && <div className="alert err">{err}</div>}
      <div className="muted small" style={{ marginTop: 8 }}>Нажмите на лицензию, чтобы открыть её обязательства. Карьер относится к одному участку недр: если отметить его в другой лицензии, прежняя привязка снимется. Система предупреждает за 180 дней до окончания лицензии и за 45 дней до срока обязательства.</div>
    </div>
  )
}
