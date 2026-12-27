import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, type Dashboard } from '../api'
import { useAuth } from '../auth'
import { Head } from '../components/Layout'
import { dateRu, num, plural, rub, STATUS } from '../format'

const MONTH_GEN = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря']
const MONTH_NOM = ['январь', 'февраль', 'март', 'апрель', 'май', 'июнь', 'июль', 'август', 'сентябрь', 'октябрь', 'ноябрь', 'декабрь']
const GROUPS: Record<string, [string, string]> = { done: ['Выполнены', 'var(--sand)'], in_work: ['В работе', 'var(--graphite)'], new: ['Новые', 'var(--sand-soft)'], cancelled: ['Отменены', '#c9c4bb'] }
const dur = (m: number | null) => m === null ? '—' : m >= 60 ? `${Math.floor(m / 60)} ч ${m % 60} мин` : `${m} мин`

export default function Overview() {
  const q = useQuery({ queryKey: ['dashboard'], queryFn: () => api.get<Dashboard>('/api/dashboard'), refetchInterval: 30000 })
  const d = q.data
  if (!d) return <><Head sub="Панель управления" title="Обзор предприятия" /><div className="spinner">{q.error ? (q.error as Error).message : 'Загрузка…'}</div></>
  return (
    <>
      <Head sub="Панель управления" title="Обзор предприятия" />
      <TodayCard d={d} />
      <div className="dash-row">
        <BigOrder d={d} />
        <Sites d={d} />
      </div>
      <div className="dash-row">
        <Sales d={d} />
        <ForecastCard d={d} />
      </div>
      <div className="dash-3">
        <OrdersDonut d={d} />
        <ProductionWeek d={d} />
        <FleetCard d={d} />
      </div>
      <NextDay d={d} />
    </>
  )
}

function TodayCard({ d }: { d: Dashboard }) {
  const t = d.today
  const [all, setAll] = useState(false)
  const items = all ? d.attention : d.attention.slice(0, 4)
  return (
    <div className="card dash-today">
      <div className="dash-left">
        <div className="tabs">
          <span className="chip sand">В пути · {t.en_route}</span>
          <span className="chip plain">Ждут погрузки · {t.planned}</span>
          <span className="chip plain">Доставлено · {t.delivered}</span>
        </div>
        <div className="muted">{t.plan_status ? `Выполнение плана рейсов на ${dateRu(d.date)}` : 'План рейсов на сегодня не составлен'}</div>
        <div className="dash-big">{t.done_pct}<small>%</small></div>
        <div className="bar" style={{ width: 200 }}><div style={{ width: `${t.done_pct}%` }} /></div>
        <div style={{ display: 'flex', gap: 12, marginTop: 6 }}>
          <div className="mini"><span>Пробег</span><b>{num(t.km)} км</b></div>
          <div className="mini"><span>Ср. рейс</span><b>{dur(t.avg_trip_min)}</b></div>
          <div className="mini"><span>Вывезено</span><b>{num(t.shipped_m3)} м³</b></div>
        </div>
        {!t.plan_status && <Link className="btn btn-main" style={{ alignSelf: 'flex-start', marginTop: 8 }} to="/trips">Составить план</Link>}
      </div>
      <div className="dash-att">
        <div className="head"><h3 className="t">Внимание</h3>{d.attention.length > 4 && <button className="btn btn-text" onClick={() => setAll(!all)}>{all ? 'Свернуть' : `Все ${d.attention.length}`}</button>}</div>
        {d.attention.length === 0 && <div className="muted small">Всё в порядке: нет задержек, ремонтов и истекающих сроков</div>}
        {items.map((a, i) => (
          <Link key={i} to={a.link} className="att">
            <span className={`dot ${a.level}`} />
            <div><b>{a.title}</b><div className="muted small">{a.text}</div></div>
          </Link>
        ))}
      </div>
    </div>
  )
}

function Ring({ pct, size = 88 }: { pct: number; size?: number }) {
  const r = size / 2 - 8, c = 2 * Math.PI * r
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`}>
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--sand-light)" strokeWidth={10} />
      {pct > 0 && <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--sand)" strokeWidth={10} strokeLinecap="round"
        strokeDasharray={`${c * Math.min(pct, 100) / 100} ${c}`} transform={`rotate(-90 ${size / 2} ${size / 2})`} />}
      <text x="50%" y="50%" dominantBaseline="central" textAnchor="middle" fontWeight={800} fontSize={15} fill="var(--text)">{pct} %</text>
    </svg>
  )
}

function BigOrder({ d }: { d: Dashboard }) {
  const o = d.big_order
  // «ООО «ДорСтройПроект»» → ДС, «ГУП «Брянскавтодор»» → БР
  const name = o?.client_name.replace(/^(ООО|АО|ПАО|ЗАО|ГУП|МУП|ИП)\s+/, '').replace(/[«»"]/g, '') ?? ''
  const caps = name.match(/[А-ЯЁA-Z]/g) ?? []
  const initials = (caps.length >= 2 ? caps.slice(0, 2).join('') : name.slice(0, 2)).toUpperCase()
  return (
    <div className="card grow dash-card">
      <div className="head"><h3 className="t">Крупный заказ в работе</h3><Link className="btn btn-text" to="/orders">Все заказы</Link></div>
      {!o ? <div className="muted">Сейчас нет заказов в работе</div> : <>
        <div style={{ display: 'flex', gap: 14, alignItems: 'center' }}>
          <div className="avatar" style={{ width: 48, height: 48, fontSize: 16, background: 'var(--page)', color: 'var(--text)' }}>{initials}</div>
          <div><b style={{ fontSize: 16 }}>{o.client_name}</b>
            <div className="muted small">Заказ {o.number}{o.procurement_no ? ` · закупка № ${o.procurement_no}` : o.contract_number ? ` · договор № ${o.contract_number}` : ''}</div>
            <div className="muted small">{o.product_name}{o.address ? ` · ${o.address}, ${num(o.distance_km)} км` : ' · самовывоз'}</div></div>
        </div>
        <div className="subform dash-order">
          <div><span className="muted small">Объём</span><b className="num-l" style={{ color: 'var(--sand)', fontSize: 26 }}>{num(o.volume_m3)}</b>
            <span className="muted small">{o.contract_volume ? `из ${num(o.contract_volume)} м³ по договору` : 'м³'}</span></div>
          <div><span className="muted small">Вывезено</span><Ring pct={o.shipped_pct} /></div>
          <div><span className="muted small">Срок</span><b>{o.desired_date ? `до ${new Date(o.desired_date).getDate()} ${MONTH_GEN[new Date(o.desired_date).getMonth()]}` : 'не указан'}</b></div>
          <div><span className="muted small">Статус</span><span className={`chip ${STATUS[o.status][1]}`}>{STATUS[o.status][0]}</span>
            {o.trips_left > 0 && <span className="muted small">Осталось {plural(o.trips_left, 'рейс', 'рейса', 'рейсов')}</span>}</div>
        </div>
        <div className="subform" style={{ flexDirection: 'row', alignItems: 'center', background: '#fff', border: '1px solid var(--line)' }}>
          <div className="grow"><span className="muted small">Сумма заказа с НДС</span><div style={{ fontSize: 20, fontWeight: 800 }}>{rub(o.amount)}</div></div>
          <span className={`chip ${o.paid_pct >= 100 ? 'ok' : o.paid_pct > 0 ? 'ok' : 'warn'}`}>{o.paid_pct >= 100 ? 'Оплачено' : o.paid_pct > 0 ? `Оплачено ${o.paid_pct} %` : 'Не оплачено'}</span>
        </div>
      </>}
    </div>
  )
}

function Sites({ d }: { d: Dashboard }) {
  const cap = d.stock.sites.map(s => s.capacity_m3)
  return (
    <div className="card dash-card" style={{ width: 380 }}>
      <div className="head"><h3 className="t">Заполненность площадок</h3><Link className="btn btn-text" to="/stock">Подробнее</Link></div>
      {d.stock.sites.map((s, i) => (
        <div key={s.name} style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <span className="muted small">Песок «{s.product_name}»</span>
          <div><b style={{ fontSize: 28, fontWeight: 800 }}>{s.fill_pct}</b> <b>%</b> <span className="muted small" style={{ marginLeft: 8 }}>{num(s.volume_m3)} м³</span></div>
          <div className="bar"><div style={{ width: `${s.fill_pct}%`, background: i ? 'var(--graphite)' : 'var(--sand)' }} /></div>
        </div>
      ))}
      <div className="grid2" style={{ marginTop: 'auto' }}>
        <div><span className="muted small">Добыто сегодня</span><div><b>{num(d.stock.produced_today)} м³</b></div></div>
        <div><span className="muted small">Вместимость</span><div><b>{cap.every(c => c === cap[0]) ? `${cap.length} × ${num(cap[0])} м³` : cap.map(num).join(' + ') + ' м³'}</b></div></div>
      </div>
    </div>
  )
}

function Sales({ d }: { d: Dashboard }) {
  const W = 640, H = 170, P = 20
  const vals = d.sales.map(s => s.volume_m3)
  const max = Math.max(...vals, 1)
  const x = (i: number) => P + i * (W - 2 * P) / (vals.length - 1)
  const y = (v: number) => H - P - v / max * (H - 2 * P - 10)
  // незаконченный текущий месяц рисуется пунктиром, чтобы не выглядеть как падение продаж
  const partial = d.sales[d.sales.length - 1]?.partial
  const full = partial ? vals.slice(0, -1) : vals
  const line = full.map((v, i) => `${i ? 'L' : 'M'}${x(i)},${y(v)}`).join(' ')
  const tail = partial ? `M${x(vals.length - 2)},${y(vals[vals.length - 2])} L${x(vals.length - 1)},${y(vals[vals.length - 1])}` : ''
  const total = vals.reduce((a, b) => a + b, 0)
  return (
    <div className="card grow dash-card">
      <div className="head"><h3 className="t">Продажи за 12 месяцев, м³</h3><span className="muted small">всего {num(total)} м³</span></div>
      <svg viewBox={`0 0 ${W} ${H + 22}`} style={{ width: '100%', height: 'auto' }}>
        <defs><linearGradient id="sg" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor="var(--sand)" stopOpacity=".25" /><stop offset="1" stopColor="var(--sand)" stopOpacity="0" /></linearGradient></defs>
        {[0.25, 0.5, 0.75].map(k => <line key={k} x1={P} x2={W - P} y1={H * k} y2={H * k} stroke="var(--line)" />)}
        <path d={`${line} L${x(full.length - 1)},${H - P} L${x(0)},${H - P} Z`} fill="url(#sg)" />
        <path d={line} fill="none" stroke="var(--sand)" strokeWidth={2.5} />
        {tail && <path d={tail} fill="none" stroke="var(--sand)" strokeWidth={2} strokeDasharray="5 5" opacity={0.7} />}
        {vals.map((v, i) => <g key={i}><circle cx={x(i)} cy={y(v)} r={4.5} fill="#fff" stroke="var(--sand)" strokeWidth={2} />
          {v > 0 && <title>{d.sales[i].label}: {num(v)} м³</title>}
          <text x={x(i)} y={H + 16} textAnchor="middle" fontSize={11} fill="var(--text-2)">{d.sales[i].label}{d.sales[i].partial ? '*' : ''}</text></g>)}
      </svg>
      {partial && <div className="muted small">* {MONTH_NOM[new Date(d.date).getMonth()]} — по {new Date(d.date).getDate()}-е число, месяц ещё не закончился</div>}
    </div>
  )
}

function ForecastCard({ d }: { d: Dashboard }) {
  const nav = useNavigate()
  const f = d.forecast
  const next = new Date(d.date); next.setMonth(next.getMonth() + 1, 1)
  return (
    <div className="card dash-card dash-dark" style={{ width: 380 }}>
      <div className="head"><h3 className="t" style={{ color: '#fff' }}>Прогноз спроса</h3><span className="chip dark">{MONTH_NOM[next.getMonth()]}</span></div>
      {f ? <>
        <div><b style={{ fontSize: 40, fontWeight: 800 }}>{num(f.value_m3)}</b> <b>м³</b></div>
        <div style={{ color: 'var(--text-dark)' }}>прогноз продаж на {MONTH_NOM[new Date(f.month).getMonth()]} · рекомендуемая добыча {num(f.plan_m3)} м³</div>
        <MiniLine values={f.values.map(v => v.value_m3)} />
        <div className="head" style={{ marginTop: 'auto' }}><span className="t small" style={{ color: 'var(--text-dark)' }}>Модель {f.model}{f.mape !== null ? ` · MAPE ${num(f.mape)} %` : ''}</span>
          <button className="btn btn-light" onClick={() => nav('/forecast')}>Открыть прогноз</button></div>
      </> : <>
        <div style={{ fontSize: 22, fontWeight: 800, marginTop: 8 }}>Не утверждён</div>
        <div style={{ color: 'var(--text-dark)' }}>Постройте прогноз спроса и план добычи на экране «Прогноз» — после утверждения директором он появится здесь.</div>
        <button className="btn btn-light" style={{ marginTop: 'auto', alignSelf: 'flex-start' }} onClick={() => nav('/forecast')}>Открыть прогноз</button>
      </>}
    </div>
  )
}

function MiniLine({ values }: { values: number[] }) {
  const W = 300, H = 70, max = Math.max(...values, 1), min = Math.min(...values, 0)
  const x = (i: number) => 8 + i * (W - 16) / Math.max(values.length - 1, 1)
  const y = (v: number) => H - 8 - (v - min) / (max - min || 1) * (H - 16)
  return <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%' }}>
    <path d={values.map((v, i) => `${i ? 'L' : 'M'}${x(i)},${y(v)}`).join(' ')} fill="none" stroke="#fff" strokeWidth={2} />
    {values.map((v, i) => <circle key={i} cx={x(i)} cy={y(v)} r={4} fill="var(--graphite)" stroke={i ? '#fff' : 'var(--sand)'} strokeWidth={2} />)}
  </svg>
}

function OrdersDonut({ d }: { d: Dashboard }) {
  const m = d.orders_month
  const R = 48, C = 2 * Math.PI * R
  let acc = 0
  const month = MONTH_NOM[new Date(d.date).getMonth()]
  return (
    <div className="card dash-card">
      <h3>Заказы за {month}</h3>
      <div style={{ display: 'flex', gap: 18, alignItems: 'center' }}>
        <svg width={120} height={120} viewBox="0 0 120 120">
          <circle cx={60} cy={60} r={R} fill="none" stroke="var(--page)" strokeWidth={20} />
          {m.total > 0 && m.groups.map(g => {
            const len = C * g.count / m.total
            const el = <circle key={g.key} cx={60} cy={60} r={R} fill="none" stroke={GROUPS[g.key][1]} strokeWidth={20}
              strokeDasharray={`${len} ${C}`} strokeDashoffset={-acc} transform="rotate(-90 60 60)" />
            acc += len
            return el
          })}
          <text x={60} y={60} dominantBaseline="central" textAnchor="middle" fontWeight={800} fontSize={20} fill="var(--text)">{m.total}</text>
        </svg>
        <div className="grow" style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {m.groups.map(g => <div key={g.key} className="legend"><span style={{ background: GROUPS[g.key][1] }} />{GROUPS[g.key][0]}<b>{g.pct} %</b></div>)}
        </div>
      </div>
    </div>
  )
}

function ProductionWeek({ d }: { d: Dashboard }) {
  const w = d.production_week
  const max = Math.max(...w.days.map(x => x.volume_m3), 1)
  return (
    <div className="card dash-card">
      <h3>Добыча за неделю</h3>
      <div><b style={{ fontSize: 26, fontWeight: 800 }}>{num(w.total)}</b> <span className="muted small">м³</span>
        {w.change_pct !== null && <span className={w.change_pct >= 0 ? 'ok-t' : 'warn-t'} style={{ marginLeft: 8, fontWeight: 700, fontSize: 13 }}>{w.change_pct >= 0 ? '▲' : '▼'} {Math.abs(w.change_pct)} %</span>}</div>
      <div className="bars">
        {w.days.map(x => <div key={x.date} title={`${dateRu(x.date)}: ${num(x.volume_m3)} м³`}>
          <div className="col"><div style={{ height: `${Math.max(x.volume_m3 / max * 100, 3)}%`, background: x.volume_m3 ? 'var(--sand)' : 'var(--line)' }} /></div>
          <span>{dateRu(x.date).slice(0, 5)}</span></div>)}
      </div>
    </div>
  )
}

function FleetCard({ d }: { d: Dashboard }) {
  return (
    <div className="card dash-card">
      <div className="head"><h3 className="t">Техника</h3><Link className="btn btn-text" to="/fleet">Все</Link></div>
      {d.fleet.kinds.map(k => (
        <div key={k.kind} className="att" style={{ padding: '4px 0' }}>
          <span className={`vico ${k.working < k.total ? 'warn' : 'ok'}`}>▣</span>
          <div><b>{k.label}</b><div className="muted small">{k.working} из {k.total} в работе</div></div>
        </div>
      ))}
      {d.fleet.off.slice(0, 2).map(v => (
        <div key={v.id} className="att" style={{ padding: '4px 0' }}>
          <span className="vico warn">!</span>
          <div><b>{v.name}</b><div className="muted small">{v.status === 'repair' ? 'ремонт' : 'ТО'}{v.until ? ` до ${dateRu(v.until).slice(0, 5)}` : ''}</div></div>
        </div>
      ))}
    </div>
  )
}

function NextDay({ d }: { d: Dashboard }) {
  const { user } = useAuth()
  const n = d.next_day
  const label = n.plan_status === 'approved' ? 'План на завтра утверждён' : n.plan_status === 'draft' ? 'План на завтра составлен — проверьте и утвердите' : 'Спланировать рейсы на завтра'
  return (
    <div className="banner">
      <div className="vico" style={{ background: 'var(--sand)', color: '#fff', width: 48, height: 48, borderRadius: '50%', fontSize: 20 }}>➜</div>
      <div className="grow"><div style={{ fontSize: 18, fontWeight: 700 }}>{label}</div>
        <div className="lbl">{plural(n.orders, 'заказ', 'заказа', 'заказов')} с доставкой в работе · {plural(n.trucks, 'самосвал', 'самосвала', 'самосвалов')} на линии · {dateRu(n.date)}</div></div>
      {(user?.role === 'manager' || user?.role === 'admin' || user?.role === 'director') && <Link className="btn btn-light" to="/trips">{n.plan_status ? 'Открыть план' : 'Рассчитать рейсы'} →</Link>}
    </div>
  )
}
