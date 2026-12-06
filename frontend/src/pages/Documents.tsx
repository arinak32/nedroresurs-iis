import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, openFile, type Doc, type DocKind, type DocsPage } from '../api'
import { useAuth } from '../auth'
import { Head } from '../components/Layout'
import { dateRu, m3, plural, rub } from '../format'

export const KIND_RU: Record<DocKind, string> = { invoice: 'Счёт', waybill: 'Транспортная накладная', upd: 'УПД' }
const TABS: (DocKind | '')[] = ['', 'invoice', 'waybill', 'upd']
const PAY: Record<Doc['payment'], [string, string]> = { paid: ['Оплачен', 'ok'], partial: ['Частично', 'warn'], unpaid: ['Не оплачен', 'err'], none: ['—', ''] }
const iso = (d: Date) => d.toISOString().slice(0, 10)

export default function Documents() {
  const { user } = useAuth()
  const qc = useQueryClient()
  const canPay = user?.role === 'accountant'
  const [kind, setKind] = useState<DocKind | ''>('')
  const [unpaid, setUnpaid] = useState(false)
  const [q, setQ] = useState('')
  const [sel, setSel] = useState<Doc | null>(null)
  const [err, setErr] = useState('')
  const [pay, setPay] = useState({ amount: '', date: iso(new Date()) })
  const now = new Date()
  const [reg, setReg] = useState({ from: iso(new Date(now.getFullYear(), now.getMonth(), 1)), to: iso(now) })

  const data = useQuery({ queryKey: ['documents', kind, unpaid, q], placeholderData: keepPreviousData, refetchInterval: 30000,
    queryFn: () => api.get<DocsPage>('/api/documents', { kind, unpaid: unpaid || undefined, q }) })
  const d = data.data
  const all = Object.values(d?.counts ?? {}).reduce((a, b) => a + (b ?? 0), 0)
  const month = now.toLocaleDateString('ru-RU', { month: 'long' })

  const run = async (fn: () => Promise<unknown>) => { setErr(''); try { await fn() } catch (e) { setErr((e as Error).message) } }
  const savePay = () => run(async () => {
    const r = await api.post<Doc>(`/api/documents/${sel!.id}/payment`, { amount: Number(pay.amount.replace(',', '.')), paid_on: pay.date })
    setSel(r); setPay({ ...pay, amount: '' })
    qc.invalidateQueries({ queryKey: ['documents'] }); qc.invalidateQueries({ queryKey: ['orders'] })
  })

  return (
    <>
      <Head sub={plural(all, 'документ', 'документа', 'документов')} title="Документы">
        <input className="input" style={{ width: 220 }} placeholder="Клиент, № заказа или документа" value={q} onChange={e => setQ(e.target.value)} />
      </Head>
      <div className="grid3">
        <div className="card kpi"><span>Выставлено за {month}</span><b>{rub(d?.month_issued)}</b></div>
        <div className="card kpi"><span>Оплачено за {month}</span><b className="ok-t">{rub(d?.month_paid)}</b></div>
        <div className="card kpi"><span>Ждут оплаты</span><b className={Number(d?.month_unpaid) ? 'warn-t' : ''}>{rub(d?.month_unpaid)}</b>
          <small>{d ? plural(d.unpaid_count, 'документ', 'документа', 'документов') : ''}</small></div>
      </div>
      <div className="head">
        <div className="tabs t">
          {TABS.map(k => <button key={k} className={`tab ${kind === k ? 'on' : ''}`} onClick={() => setKind(k)}>{k ? KIND_RU[k] : 'Все'}<small>{k ? d?.counts[k] ?? 0 : all}</small></button>)}
          <button className={`tab ${unpaid ? 'on' : ''}`} onClick={() => setUnpaid(!unpaid)}>Неоплаченные<small>{d?.unpaid_count ?? 0}</small></button>
        </div>
      </div>
      <div className="row">
        <div className="card grow" style={{ padding: '10px 12px' }}>
          {data.isLoading ? <div className="spinner">Загрузка…</div> : d?.items.length ? (
            <table className="t">
              <thead><tr><th>Документ</th><th>Дата</th><th>Клиент</th><th>Заказ</th><th>Объём</th><th>Сумма</th><th>Оплата</th></tr></thead>
              <tbody>{d.items.map(x => (
                <tr key={x.id} className={`click ${sel?.id === x.id ? 'sel' : ''}`} onClick={() => { setSel(x); setErr(''); setPay({ ...pay, amount: '' }) }}>
                  <td><b>{KIND_RU[x.kind]}</b><div className="sub">№ {x.number}</div></td>
                  <td>{dateRu(x.doc_date)}</td><td>{x.client_name}</td><td>{x.order_number}</td>
                  <td>{x.volume_m3 ? m3(x.volume_m3) : '—'}</td><td style={{ whiteSpace: 'nowrap' }}>{rub(x.amount)}</td>
                  <td>{x.payment === 'none' ? <span className="muted">—</span> : <span className={`chip ${PAY[x.payment][1]}`}>{PAY[x.payment][0]}</span>}</td>
                </tr>))}</tbody>
            </table>
          ) : <div className="spinner">Документов нет. Счёт появляется, когда менеджер выставляет его по заказу; накладная и УПД — когда водитель отмечает доставку рейса.</div>}
        </div>
        <div className="card side-card">
          {sel ? <>
            <div className="head"><div className="t"><h2>{KIND_RU[sel.kind]} № {sel.number}</h2><div className="muted small">от {dateRu(sel.doc_date)}</div></div>
              {sel.payment !== 'none' && <span className={`chip ${PAY[sel.payment][1]}`}>{PAY[sel.payment][0]}</span>}</div>
            <div className="kv"><span>Клиент</span><span>{sel.client_name}</span></div>
            <div className="kv"><span>Заказ</span><span>{sel.order_number}</span></div>
            {sel.volume_m3 && <div className="kv"><span>Объём</span><span>{m3(sel.volume_m3)}</span></div>}
            <div className="kv"><span>Сумма</span><span>{rub(sel.amount)}</span></div>
            <div className="kv"><span>в т. ч. НДС</span><span>{rub(sel.vat)}</span></div>
            {sel.payment !== 'none' && <>
              <div className="kv"><span>Оплачено</span><span>{rub(sel.paid_amount)}{sel.paid_at ? ` · ${dateRu(sel.paid_at)}` : ''}</span></div>
              {sel.payment !== 'paid' && <div className="kv"><span>Остаток</span><span className="warn-t">{rub(Number(sel.amount) - Number(sel.paid_amount))}</span></div>}
            </>}
            <button className="btn btn-dark" onClick={() => run(() => openFile(`/api/documents/${sel.id}/pdf`))}>Открыть PDF</button>
            <button className="btn btn-light" onClick={() => run(() => openFile(`/api/documents/${sel.id}/pdf`, `${KIND_RU[sel.kind]} ${sel.number}.pdf`))}>Скачать PDF</button>
            {canPay && (sel.payment === 'unpaid' || sel.payment === 'partial') && (
              <div className="subform">
                <h3>Поступила оплата</h3>
                <div className="grid2">
                  <div className="field"><label>Сумма, ₽</label><input className="input" inputMode="decimal" value={pay.amount} placeholder={String(Number(sel.amount) - Number(sel.paid_amount))} onChange={e => setPay({ ...pay, amount: e.target.value })} /></div>
                  <div className="field"><label>Дата</label><input className="input" type="date" value={pay.date} onChange={e => setPay({ ...pay, date: e.target.value })} /></div>
                </div>
                <div className="grid2">
                  <button className="btn btn-light" onClick={() => setPay({ ...pay, amount: String(Number(sel.amount) - Number(sel.paid_amount)) })}>Вся сумма</button>
                  <button className="btn btn-main" disabled={!Number(pay.amount.replace(',', '.'))} onClick={savePay}>Отметить</button>
                </div>
                <div className="muted small">Когда счёт оплачен полностью, заказ переходит в планирование рейсов</div>
              </div>)}
            {sel.kind === 'upd' && <div className="muted small">УПД со статусом 1: счёт-фактура и передаточный документ.{sel.payment === 'none' ? ' Оплата по этому заказу ведётся по счёту.' : ' Заказ по договору — оплата отмечается по УПД.'}</div>}
            {sel.kind === 'waybill' && <div className="muted small">Форма по постановлению Правительства РФ № 2200. С 1 сентября 2026 г. накладная передаётся оператору ЭПД в электронном виде</div>}
          </> : <><h3>Выберите документ</h3><div className="muted small">Здесь откроется карточка документа с печатной формой и оплатой</div></>}
          <div className="subform" style={{ marginTop: 10 }}>
            <h3>Реестр документов</h3>
            <div className="grid2">
              <div className="field"><label>С</label><input className="input" type="date" value={reg.from} onChange={e => setReg({ ...reg, from: e.target.value })} /></div>
              <div className="field"><label>По</label><input className="input" type="date" value={reg.to} onChange={e => setReg({ ...reg, to: e.target.value })} /></div>
            </div>
            <button className="btn btn-light" onClick={() => run(() => openFile(`/api/documents/registry?date_from=${reg.from}&date_to=${reg.to}`, `Реестр ${reg.from} — ${reg.to}.xlsx`))}>Выгрузить в Excel</button>
          </div>
          {err && <div className="alert err">{err}</div>}
        </div>
      </div>
    </>
  )
}
