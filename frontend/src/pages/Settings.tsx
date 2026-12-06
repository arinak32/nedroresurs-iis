import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { api, type Company, type Product, type Tariffs } from '../api'
import { Head } from '../components/Layout'
import { rub } from '../format'

const FIELDS: [keyof Company, string, string?][] = [
  ['name', 'Полное наименование'], ['short_name', 'Краткое наименование'], ['inn', 'ИНН', '10 или 12 цифр'], ['kpp', 'КПП', '9 цифр'],
  ['ogrn', 'ОГРН', '13 цифр'], ['address', 'Юридический адрес'], ['phone', 'Телефон'], ['email', 'Электронная почта'],
  ['bank', 'Банк'], ['bik', 'БИК', '9 цифр'], ['corr_account', 'Корреспондентский счёт', '20 цифр'], ['account', 'Расчётный счёт', '20 цифр'],
  ['director', 'Директор (Фамилия И. О.)'], ['director_gen', 'Директор в родительном падеже', 'Иванова Ивана Ивановича'], ['accountant', 'Бухгалтер (Фамилия И. О.)'], ['loading_address', 'Адрес места погрузки (для ТН)'],
  ['invoice_due_days', 'Срок оплаты счёта, дней'],
]
const TARIFF: [keyof Omit<Tariffs, 'prices'>, string][] = [
  ['delivery_step_km', 'Шаг тарифа доставки, км'], ['delivery_step_price', 'Цена шага, ₽ за 1 м³'], ['vat_rate', 'Ставка НДС, %'], ['truck_capacity_m3', 'Вместимость самосвала, м³'],
]

export default function Settings() {
  const qc = useQueryClient()
  const company = useQuery({ queryKey: ['company'], queryFn: () => api.get<Company>('/api/settings/company') })
  const tariffs = useQuery({ queryKey: ['tariffs'], queryFn: () => api.get<Tariffs>('/api/settings/tariffs') })
  const products = useQuery({ queryKey: ['products'], queryFn: () => api.get<Product[]>('/api/products') })
  const [co, setCo] = useState<Company | null>(null)
  const [tf, setTf] = useState<Tariffs | null>(null)
  const [msg, setMsg] = useState<[string, string] | null>(null)
  useEffect(() => { if (company.data) setCo(company.data) }, [company.data])
  useEffect(() => { if (tariffs.data) setTf(tariffs.data) }, [tariffs.data])

  const save = async (what: 'co' | 'tf') => {
    setMsg(null)
    try {
      if (what === 'co') setCo(await api.put<Company>('/api/settings/company', co))
      else { setTf(await api.put<Tariffs>('/api/settings/tariffs', tf)); qc.invalidateQueries({ queryKey: ['products'] }) }
      setMsg(['ok', 'Сохранено'])
    } catch (e) { setMsg(['err', (e as Error).message]) }
  }

  return (
    <>
      <Head sub="Администрирование" title="Настройки" />
      {msg && <div className={`alert ${msg[0]}`}>{msg[1]}</div>}
      <div className="row">
        <div className="card grow" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div className="head"><h2 className="t">Реквизиты предприятия</h2><button className="btn btn-main" disabled={!co} onClick={() => save('co')}>Сохранить</button></div>
          <div className="muted small">Подставляются в счета, транспортные накладные, УПД и договоры. Вводятся только здесь и хранятся в базе данных, а не в коде программы.</div>
          {co && <div className="grid2">
            {FIELDS.map(([k, label, hint]) => (
              <div key={k} className="field" style={k === 'name' || k === 'address' || k === 'bank' ? { gridColumn: 'span 2' } : undefined}>
                <label>{label}</label>
                <input className="input" value={co[k]} placeholder={hint} onChange={e => setCo({ ...co, [k]: e.target.value.trim() === '' ? '' : e.target.value })} />
              </div>))}
          </div>}
        </div>
        <div className="card side-card">
          <div className="head"><h2 className="t">Тарифы</h2><button className="btn btn-main" disabled={!tf} onClick={() => save('tf')}>Сохранить</button></div>
          {tf && <>
            {TARIFF.map(([k, label]) => <div key={k} className="field"><label>{label}</label>
              <input className="input" type="number" value={tf[k]} onChange={e => setTf({ ...tf, [k]: e.target.value })} /></div>)}
            <h3 style={{ marginTop: 8 }}>Цена песка за 1 м³ с НДС</h3>
            {products.data?.map(p => <div key={p.id} className="field"><label>{p.name}</label>
              <input className="input" type="number" value={tf.prices[p.id] ?? ''} onChange={e => setTf({ ...tf, prices: { ...tf.prices, [p.id]: e.target.value } })} /></div>)}
            <div className="muted small">Доставка: {rub(tf.delivery_step_price)} за каждые {tf.delivery_step_km} км пути туда и обратно. Новые цены действуют для новых заказов; цены по договорам не меняются.</div>
          </>}
        </div>
      </div>
    </>
  )
}
