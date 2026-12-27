import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, patch, type Plan, type PlanSummary, type RouteParams, type Trip } from '../api'
import { useAuth } from '../auth'
import { Head } from '../components/Layout'
import RouteMap, { truckColor } from '../components/RouteMap'
import { m3, num, plural } from '../format'

const TRIP_STATUS: Record<string, [string, string]> = {
  planned: ['Запланирован', 'info'], en_route: ['В пути', 'sand'], delivered: ['Доставлен', 'ok'], cancelled: ['Отменён', 'err'],
}
const SHIFT_H = 12, SPEED = 45, LOAD_H = 0.5
// distance_km — пробег туда и обратно; плюс доп. время на выгрузку, если водитель его запросил
const hours = (t: Trip) => Number(t.distance_km ?? 0) / SPEED + LOAD_H + t.wait_minutes / 60

function tomorrow() { const d = new Date(); d.setDate(d.getDate() + 1); return d.toISOString().slice(0, 10) }

export default function Trips() {
  const { user } = useAuth()
  const qc = useQueryClient()
  const [day, setDay] = useState(tomorrow())
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [unplanned, setUnplanned] = useState<Plan['unplanned']>([])
  const [mapTruck, setMapTruck] = useState<number | null>(null)
  const [showParams, setShowParams] = useState(false)
  const canEdit = user?.role === 'manager'
  // утверждённый план обновляется каждые 15 секунд: отметки водителей появляются без перезагрузки страницы
  const plan = useQuery({ queryKey: ['plan', day], queryFn: () => api.get<Plan | null>('/api/route-plans', { plan_date: day }),
    refetchInterval: q => (q.state.data?.status === 'approved' ? 15000 : false) })
  const p = plan.data

  const run = async (fn: () => Promise<Plan>) => {
    setErr(''); setBusy(true)
    try { const r = await fn(); qc.setQueryData(['plan', day], r); return r } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  const calc = async () => { const r = await run(() => api.post<Plan>('/api/route-plans', { plan_date: day })); setUnplanned(r?.unplanned ?? []) }
  const approve = () => run(() => api.post<Plan>(`/api/route-plans/${p!.id}/approve`))
  const move = (t: Trip, vehicle_id: number) => run(() => patch<Plan>(`/api/route-plans/${p!.id}/trips/${t.id}`, { vehicle_id }))

  const draft = p?.status === 'draft'
  const delivered = p?.trips.filter(t => t.status === 'delivered').length ?? 0

  return (
    <>
      <Head sub={`План на ${new Date(day).toLocaleDateString('ru-RU', { weekday: 'long', day: 'numeric', month: 'long' })}`} title="Рейсы">
        <input className="input" type="date" style={{ width: 170 }} value={day} onChange={e => { setDay(e.target.value); setUnplanned([]) }} />
        <button className="btn btn-light" onClick={() => setShowParams(v => !v)}>Параметры рейсов</button>
        {canEdit && (!p || draft) && <button className="btn btn-main" disabled={busy} onClick={calc}>{busy ? 'Оптимизируем…' : p ? 'Пересчитать план' : 'Рассчитать план →'}</button>}
      </Head>
      {err && <div className="alert err">{err}</div>}
      {showParams && <ParamsCard onSaved={() => setShowParams(false)} />}

      {p ? <>
        <div className="banner">
          <div className="grow">
            <h2 style={{ color: '#fff' }}>{draft ? 'Черновик плана' : 'План утверждён'}</h2>
            <div style={{ color: 'var(--text-dark)', marginTop: 6 }}>
              {plural(p.orders_count, 'заказ', 'заказа', 'заказов')} · {plural(new Set(p.trips.map(t => t.vehicle_id)).size, 'самосвал', 'самосвала', 'самосвалов')} · {plural(p.trips.length, 'рейс', 'рейса', 'рейсов')}
            </div>
          </div>
          <div><div className="lbl">Пробег по плану</div><div className="big">{num(p.total_km)} км</div><div className="lbl">туда и обратно</div></div>
          <div><div className="lbl">Вывезет</div><div className="big">{num(p.trips.reduce((a, t) => a + Number(t.planned_m3), 0))} м³</div><div className="lbl">&nbsp;</div></div>
          {!draft && <div><div className="lbl">Выполнено</div><div className="big">{delivered} / {p.trips.length}</div><div className="lbl">рейсов доставлено</div></div>}
          {canEdit && draft && <button className="btn btn-main" disabled={busy || !p.trips.length} onClick={approve}>Утвердить план</button>}
        </div>
        {p.blocked.length > 0 && (
          <div className="alert err">
            {plural(p.blocked.length, 'рейс назначен', 'рейса назначены', 'рейсов назначены')} на самосвал, который ушёл в ремонт или на ТО. Выберите для {p.blocked.length === 1 ? 'него' : 'них'} другой самосвал — рейсы выделены ниже.
          </div>
        )}
        {unplanned.length > 0 && (
          <div className="alert warn">
            Не поместилось в смену — перейдёт в план следующего дня:
            {unplanned.map(u => <div key={u.order_id} style={{ fontWeight: 500, marginTop: 4 }}>
              {u.order_number} · {u.client_name} — {m3(u.volume_m3)}, {plural(u.trips, 'рейс', 'рейса', 'рейсов')}</div>)}
          </div>
        )}
        {p.trips.length > 0 && (
          <div className="row" style={{ alignItems: 'stretch' }}>
            {p.stats && <Compare plan={p} />}
            <div className="card grow dash-card">
              <div className="head">
                <h3 className="t">Карта рейсов</h3>
                <select className="input mini" style={{ width: 190 }} value={mapTruck ?? ''} onChange={e => setMapTruck(e.target.value ? Number(e.target.value) : null)}>
                  <option value="">Все самосвалы</option>
                  {p.trucks.filter(t => p.trips.some(x => x.vehicle_id === t.id)).map(t => <option key={t.id} value={t.id}>{t.name}</option>)}
                </select>
              </div>
              <RouteMap plan={p} truckId={mapTruck} />
              <div className="muted small">Линия — рейс от карьера до клиента и обратно, цвет — самосвал; размер точки — число рейсов к клиенту. Р — стоянка, цифра — номер карьера.</div>
            </div>
          </div>
        )}
        <div className="trucks">
          {p.trucks.map((truck, ti) => {
            const list = p.trips.filter(t => t.vehicle_id === truck.id)
            const h = list.reduce((a, t) => a + hours(t), 0)
            const off = truck.status !== 'on_line'
            return (
              <div key={truck.id} className={`card truck ${off ? 'off' : ''}`}>
                <div className="head">
                  <div className="t"><h3><span className="swatch" style={{ background: truckColor(ti) }} />{truck.name}</h3><div className="muted small">{truck.driver_name ?? 'водитель не закреплён'}</div></div>
                  {off ? <span className="chip warn">{truck.status === 'repair' ? 'Ремонт' : 'ТО'}</span>
                    : <span className="muted small">{list.length} рейс. · {num(list.reduce((a, t) => a + Number(t.distance_km ?? 0), 0))} км</span>}
                </div>
                {!off && <div className="bar" title={`${h.toFixed(1)} ч из ${SHIFT_H}`}><div style={{ width: `${Math.min(100, h / SHIFT_H * 100)}%`, background: h > SHIFT_H ? 'var(--err)' : undefined }} /></div>}
                {!off && h > SHIFT_H && <div className="alert err" style={{ padding: '8px 12px' }}>Смена превышена на {Math.round((h - SHIFT_H) * 60)} мин из-за ожидания у клиентов — последний рейс может не успеть, перенесите его</div>}
                {list.map(t => (
                  <div key={t.id} className={`trip ${p.blocked.includes(t.id) ? 'blocked' : ''}`}>
                    <div className="n">{t.seq}</div>
                    <div className="grow">
                      <b>{t.client_name}</b> <span className="muted small">{t.order_number}</span>
                      <div className="muted small">{t.quarry_name} → {t.address} · {num(t.distance_km)} км · {m3(t.planned_m3)}{t.heavy_restricted ? ' · ограничение массы' : ''}</div>
                    </div>
                    {canEdit && (draft || p.blocked.includes(t.id)) ? (
                      <select className="input mini" value={truck.id} onChange={e => move(t, Number(e.target.value))}>
                        {off && <option value={truck.id} disabled>выбрать…</option>}
                        {p.trucks.filter(x => x.status === 'on_line').map(x => <option key={x.id} value={x.id}>{x.name.replace('Самосвал ', '')}</option>)}
                      </select>
                    ) : t.status === 'en_route' && t.wait_minutes > 0
                      ? <span className="chip warn" title={t.wait_reason ?? ''}>Ждёт выгрузки +{t.wait_minutes} мин</span>
                      : <span className={`chip ${TRIP_STATUS[t.status][1]}`}>{TRIP_STATUS[t.status][0]}{t.status === 'delivered' && t.wait_minutes ? ` · ожидание ${t.wait_minutes} мин` : ''}</span>}
                  </div>
                ))}
                {!off && !list.length && <div className="muted small">Рейсов нет</div>}
              </div>
            )
          })}
        </div>
      </> : (
        <div className="card">
          {plan.isLoading ? 'Загрузка…' : <>Плана на эту дату ещё нет.{canEdit && ' Нажмите «Рассчитать план»: система возьмёт подтверждённые заказы с доставкой, разделит их на рейсы по 30 м³ и оптимально распределит между самосвалами на линии — сначала просроченные, затем так, чтобы за смену вывезти как можно больше.'}</>}
        </div>
      )}
    </>
  )
}

const RU_ALG: Record<string, string> = { optimal: 'Оптимизация', baseline: 'По очереди' }

/** Сравнение оптимального плана с распределением «по очереди», как это делает диспетчер вручную. */
function Compare({ plan }: { plan: Plan }) {
  const st = plan.stats!
  const b = st.baseline, o = st.optimal
  const rows: [string, (x: PlanSummary) => string, (x: PlanSummary) => number, 'max' | 'min'][] = [
    ['Рейсов', x => String(x.trips), x => x.trips, 'max'],
    ['Вывезено', x => m3(x.m3), x => x.m3, 'max'],
    ['Загрузка смен', x => `${num(x.utilization)} %`, x => x.utilization, 'max'],
    ['Самая длинная смена', x => `${num(x.max_hours)} ч`, x => x.max_hours, 'min'],
    ['Не поместилось', x => x.dropped ? `${x.dropped} рейс. (${num(x.dropped_m3)} м³)` : '—', x => x.dropped, 'min'],
    ['Просроченных осталось', x => x.overdue_left ? String(x.overdue_left) : '—', x => x.overdue_left, 'min'],
    ['Пробег', x => `${num(x.km)} км`, x => x.km, 'min'],
    ['Дизельное топливо', x => `${num(x.fuel_l)} л · ${num(x.fuel_rub)} ₽`, x => x.fuel_rub, 'min'],
  ]
  let gain = ''
  if (o) {
    const dt = o.trips - b.trips
    if (dt > 0) gain = `+${plural(dt, 'рейс', 'рейса', 'рейсов')} (+${num(o.m3 - b.m3)} м³) за смену по сравнению с распределением по очереди`
    else if (o.overdue_left < b.overdue_left) gain = `Просроченных рейсов вне плана: ${o.overdue_left} вместо ${b.overdue_left}`
  }
  return (
    <div className="card dash-card" style={{ width: 460 }}>
      <h3>Оптимизация плана</h3>
      <div className="muted small">{st.jobs} рейс. к выполнению ({num(st.jobs_m3)} м³). Расстояния: {st.distance}.</div>
      {o ? (gain ? <div className="gain">{gain}</div>
        : <div className="gain neutral">{b.dropped
          ? `Смены заполнены в обоих вариантах (${num(o.utilization)} %) — уложить больше рейсов нельзя, оставшиеся перейдут на следующий день`
          : 'Все рейсы помещаются в обоих вариантах — оптимизация выровняла смены водителей'}</div>)
        : <div className="gain neutral">План рассчитан по очереди, без оптимизации</div>}
      <div className="cmp">
        <div className="h"></div><div className="h">По очереди</div><div className="h">{o ? 'Оптимизация' : ''}</div>
        {rows.map(([label, fmt, val, dir]) => {
          const better = o && (dir === 'max' ? val(o) > val(b) : val(o) < val(b))
          return [<div key={label + 'l'} className="muted">{label}</div>, <div key={label + 'b'}>{fmt(b)}</div>,
            <div key={label + 'o'} className={better ? 'best' : ''}>{o ? fmt(o) : ''}</div>]
        })}
      </div>
      <div className="muted small">
        Алгоритм: {RU_ALG[plan.algorithm ?? 'baseline']}{o ? ` (OR-Tools, ${(o.solve_ms / 1000).toFixed(1)} с)` : ''}. Пробег одного рейса не зависит от самосвала,
        поэтому выигрыш — в том, сколько рейсов поместится в смены и какие из них выполнены в первую очередь.
      </div>
    </div>
  )
}

function ParamsCard({ onSaved }: { onSaved: () => void }) {
  const { user } = useAuth()
  const qc = useQueryClient()
  const canEdit = user?.role === 'director' || user?.role === 'admin'
  const q = useQuery({ queryKey: ['route-params'], queryFn: () => api.get<RouteParams>('/api/route-params') })
  const [v, setV] = useState<RouteParams | null>(null)
  const [err, setErr] = useState('')
  const cur = v ?? q.data
  if (!cur) return null
  const f = (k: keyof RouteParams, label: string) => (
    <div className="field"><label>{label}</label>
      <input className="input" type="number" disabled={!canEdit} value={cur[k]} onChange={e => setV({ ...cur, [k]: Number(e.target.value) })} /></div>)
  const save = async () => {
    setErr('')
    try { await api.put('/api/route-params', cur); qc.invalidateQueries({ queryKey: ['route-params'] }); onSaved() } catch (e) { setErr((e as Error).message) }
  }
  return (
    <div className="card dash-card">
      <div className="head"><h3 className="t">Параметры планирования рейсов</h3><span className="muted small">{canEdit ? 'Изменения учтутся при следующем расчёте плана' : 'Изменять может директор или администратор'}</span></div>
      <div className="grid3">
        {f('speed_kmh', 'Средняя скорость, км/ч')}{f('shift_h', 'Смена водителя, ч')}{f('time_limit_s', 'Время поиска решения, с')}
        {f('load_min', 'Погрузка на карьере, мин')}{f('unload_min', 'Выгрузка у клиента, мин')}<div />
        {f('fuel_l100', 'Расход топлива, л / 100 км')}{f('fuel_price', 'Цена дизельного топлива, ₽/л')}
      </div>
      <div className="muted small">Расход и цена топлива, время погрузки и выгрузки приняты по оценке — замените данными предприятия.</div>
      {err && <div className="alert err">{err}</div>}
      {canEdit && <button className="btn btn-main" style={{ alignSelf: 'flex-start' }} onClick={save}>Сохранить параметры</button>}
    </div>
  )
}
