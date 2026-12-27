import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { api, type ForecastView, type ModelKey, type PlanParams, type Product, type Quarry } from '../api'
import { useAuth } from '../auth'
import { Head } from '../components/Layout'
import { dateRu, num } from '../format'

const MONTHS = ['январь', 'февраль', 'март', 'апрель', 'май', 'июнь', 'июль', 'август', 'сентябрь', 'октябрь', 'ноябрь', 'декабрь']
const SHORT = ['янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек']
const MODEL_RU: Record<ModelKey, string> = { naive: 'Сезонный наивный', sarima: 'SARIMA', catboost: 'CatBoost', ensemble: 'Ансамбль' }
const mon = (s: string) => new Date(s + 'T00:00:00')
const cap = (s: string) => s[0].toUpperCase() + s.slice(1)
const k = (v: number) => (v / 1000).toLocaleString('ru-RU', { maximumFractionDigits: 1 })

export default function Forecast() {
  const { user } = useAuth()
  const qc = useQueryClient()
  const canApprove = user?.role === 'director' || user?.role === 'admin'
  const products = useQuery({ queryKey: ['products'], queryFn: () => api.get<Product[]>('/api/products') })
  const [pid, setPid] = useState(1)
  const [horizon, setHorizon] = useState(6)
  const [model, setModel] = useState<'auto' | ModelKey>('auto')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [allModels, setAllModels] = useState(false)
  const [showParams, setShowParams] = useState(false)
  const q = useQuery({ queryKey: ['forecast', pid], queryFn: () => api.get<ForecastView>('/api/forecast', { product_id: pid }) })
  const f = q.data

  const build = async () => {
    setBusy(true); setErr('')
    try {
      await api.post('/api/forecast/run', { product_id: null, horizon, model })   // оба вида песка
      qc.invalidateQueries({ queryKey: ['forecast'] }); qc.invalidateQueries({ queryKey: ['dashboard'] })
    } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  const approve = async () => {
    setErr('')
    try { await api.post(`/api/forecast/${f!.id}/approve`, {}); qc.invalidateQueries({ queryKey: ['forecast'] }); qc.invalidateQueries({ queryKey: ['dashboard'] }) }
    catch (e) { setErr((e as Error).message) }
  }

  return (
    <>
      <Head sub={f?.created_at ? `Машинное обучение · обновлено ${dateRu(f.created_at.slice(0, 10))}` : 'Машинное обучение'} title="Прогноз спроса">
        <button className="btn btn-main" disabled={busy} onClick={build}>{busy ? 'Считаю модели…' : 'Построить прогноз →'}</button>
      </Head>
      <div className="grid3" style={{ maxWidth: 900 }}>
        <div className="field"><label>Вид песка</label>
          <select className="input" value={pid} onChange={e => setPid(Number(e.target.value))}>
            {products.data?.map(p => <option key={p.id} value={p.id}>Песок «{p.name}»</option>)}</select></div>
        <div className="field"><label>Горизонт прогноза</label>
          <select className="input" value={horizon} onChange={e => setHorizon(Number(e.target.value))}>
            {[3, 6, 12].map(h => <option key={h} value={h}>{h} месяцев</option>)}</select></div>
        <div className="field"><label>Модель</label>
          <select className="input" value={model} onChange={e => setModel(e.target.value as 'auto' | ModelKey)}>
            <option value="auto">Автовыбор лучшей модели</option>
            {(Object.keys(MODEL_RU) as ModelKey[]).map(m => <option key={m} value={m}>{MODEL_RU[m]}</option>)}</select></div>
      </div>
      {err && <div className="alert err">{err}</div>}
      {busy && <div className="alert warn">Модели обучаются и проверяются на истории продаж, расчёт займёт несколько секунд</div>}
      {!f ? <div className="spinner">Загрузка…</div> : !f.id ? (
        <div className="card"><h3>Прогноз ещё не построен</h3>
          <div className="muted">Нажмите «Построить прогноз»: система обучит четыре модели на истории продаж ({f.history.length} мес.), проверит их на известных месяцах и выберет самую точную, а затем рассчитает план добычи по карьерам.</div></div>
      ) : <>
        <div className="dash-row">
          <Chart f={f} all={allModels} setAll={setAllModels} />
          <Models f={f} />
        </div>
        <div className="dash-row">
          <Plan f={f} canApprove={canApprove} approve={approve} onParams={() => setShowParams(!showParams)} />
          <Factors f={f} />
        </div>
        {showParams && <Params canEdit={canApprove} onSaved={() => setShowParams(false)} />}
      </>}
    </>
  )
}

function Chart({ f, all, setAll }: { f: ForecastView; all: boolean; setAll: (v: boolean) => void }) {
  const W = 720, H = 330, P = 26
  const hist = f.history.filter(h => !h.partial).slice(-24)
  const fc = f.forecast!
  const n = hist.length + fc.length
  const max = Math.max(...hist.map(h => h.value), ...fc.map(x => x.upper), 1) * 1.08
  const x = (i: number) => P + i * (W - 2 * P) / (n - 1)
  const y = (v: number) => H - 18 - v / max * (H - 40)
  const hi = hist.length
  const histPath = hist.map((h, i) => `${i ? 'L' : 'M'}${x(i)},${y(h.value)}`).join(' ')
  const join = hist.length ? `M${x(hi - 1)},${y(hist[hi - 1].value)} ` : ''
  const fcPath = join + fc.map((v, i) => `L${x(hi + i)},${y(v.value)}`).join(' ')
  const band = fc.map((v, i) => `${i ? 'L' : 'M'}${x(hi + i)},${y(v.upper)}`).join(' ') + ' ' +
    [...fc].reverse().map((v, i) => `L${x(hi + fc.length - 1 - i)},${y(v.lower)}`).join(' ') + ' Z'
  const labels = [...hist.map(h => h.month), ...fc.map(v => v.month)]
  const peak = fc.reduce((a, b) => (b.value > a.value ? b : a), fc[0])
  const pi = fc.indexOf(peak)
  const others = (Object.keys(MODEL_RU) as ModelKey[]).filter(m => m !== f.chosen)
  return (
    <div className="card grow dash-card">
      <div className="head"><h3 className="t">Продажи и прогноз, тыс. м³</h3>
        <div className="legend" style={{ gap: 14 }}>
          <span style={{ background: 'var(--graphite)' }} />Факт
          <span style={{ background: 'var(--sand)', marginLeft: 8 }} />Прогноз
          <span style={{ background: 'var(--sand-light)', marginLeft: 8 }} />Интервал 80 %
          <label className="small muted" style={{ marginLeft: 12, display: 'flex', gap: 4, alignItems: 'center' }}>
            <input type="checkbox" checked={all} onChange={e => setAll(e.target.checked)} />все модели</label>
        </div></div>
      <svg viewBox={`0 0 ${W} ${H + 18}`} style={{ width: '100%', height: 'auto' }}>
        <rect x={x(hi - 0.5)} y={8} width={W - P - x(hi - 0.5) + 6} height={H - 26} fill="var(--sand-light)" opacity={0.35} rx={8} />
        {[0.25, 0.5, 0.75].map(t => <line key={t} x1={P} x2={W - P} y1={8 + (H - 26) * t} y2={8 + (H - 26) * t} stroke="var(--line)" />)}
        <path d={band} fill="var(--sand)" opacity={0.18} />
        {all && others.map(m => <path key={m} d={join + fc.map((v, i) => `L${x(hi + i)},${y(v.models[m])}`).join(' ')} fill="none" stroke="var(--text-2)" strokeWidth={1} strokeDasharray="2 3" opacity={0.8}><title>{MODEL_RU[m]}</title></path>)}
        <path d={histPath} fill="none" stroke="var(--graphite)" strokeWidth={2.4} />
        <path d={fcPath} fill="none" stroke="var(--sand)" strokeWidth={2.4} strokeDasharray="7 5" />
        {fc.map((v, i) => <circle key={i} cx={x(hi + i)} cy={y(v.value)} r={4} fill="#fff" stroke="var(--sand)" strokeWidth={2}><title>{cap(MONTHS[mon(v.month).getMonth()])}: {num(v.value)} м³ ({num(v.lower)}–{num(v.upper)})</title></circle>)}
        {hist.map((h, i) => <circle key={i} cx={x(i)} cy={y(h.value)} r={8} fill="transparent"><title>{cap(MONTHS[mon(h.month).getMonth()])} {mon(h.month).getFullYear()}: {num(h.value)} м³</title></circle>)}
        <line x1={x(hi - 0.5)} x2={x(hi - 0.5)} y1={10} y2={H - 18} stroke="var(--text-2)" strokeDasharray="3 3" />
        <rect x={x(hi - 0.5) - 30} y={0} width={60} height={18} rx={9} fill="var(--graphite)" />
        <text x={x(hi - 0.5)} y={12.5} textAnchor="middle" fontSize={10.5} fill="#fff">сегодня</text>
        <g transform={`translate(${Math.min(x(hi + pi) - 46, W - P - 104)},${Math.max(y(peak.value) - 52, 22)})`}>
          <rect width={104} height={38} rx={10} fill="#fff" stroke="var(--line)" />
          <text x={10} y={15} fontSize={10.5} fill="var(--text-2)">{cap(SHORT[mon(peak.month).getMonth()])} {mon(peak.month).getFullYear()}</text>
          <text x={10} y={31} fontSize={12.5} fontWeight={700} fill="var(--sand)">≈ {k(peak.value)} тыс. м³</text>
        </g>
        {labels.map((m, i) => (i % 3 === 0 || i === labels.length - 1) && <text key={i} x={x(i)} y={H + 12} textAnchor="middle" fontSize={10.5} fill="var(--text-2)">{SHORT[mon(m).getMonth()]} {String(mon(m).getFullYear()).slice(2)}</text>)}
      </svg>
    </div>
  )
}

function Models({ f }: { f: ForecastView }) {
  const ms = [...f.models!].sort((a, b) => ['naive', 'sarima', 'catboost', 'ensemble'].indexOf(a.key) - ['naive', 'sarima', 'catboost', 'ensemble'].indexOf(b.key))
  const best = f.models!.find(m => m.key === f.chosen)!
  const naive = f.models!.find(m => m.key === 'naive')
  const gain = naive && best.key !== 'naive' ? Math.round((1 - best.mape / naive.mape) * 100) : 0
  return (
    <div className="card dash-card" style={{ width: 380 }}>
      <h3>Сравнение моделей</h3>
      <div className="muted small">Проверка на известных месяцах, которые модели не видели при обучении ({best.n} прогнозов)</div>
      <table className="t">
        <thead><tr><th>Модель</th><th>MAE</th><th>MAPE</th></tr></thead>
        <tbody>{ms.map(m => <tr key={m.key} className={m.key === f.chosen ? 'sel' : ''}><td>{m.name}</td><td>{m.mae.toLocaleString('ru-RU', { minimumFractionDigits: 1, maximumFractionDigits: 1 })}</td><td>{m.mape.toLocaleString('ru-RU', { minimumFractionDigits: 1, maximumFractionDigits: 1 })} %</td></tr>)}</tbody>
      </table>
      <div className="alert ok">✓ {f.auto ? 'Выбрана' : 'Выбрана вручную'} модель «{best.name}»{gain > 0 ? `: ошибка на ${gain} % меньше, чем у простого сезонного прогноза` : best.key === 'naive' ? ': на текущей истории простая сезонная модель точнее сложных' : ''}</div>
      <div className="muted small">MAE — средняя ошибка, тыс. м³; MAPE — средняя ошибка в процентах</div>
    </div>
  )
}

function Plan({ f, canApprove, approve, onParams }: { f: ForecastView; canApprove: boolean; approve: () => void; onParams: () => void }) {
  const cur = f.forecast![0]
  const hasCurrent = !f.plan!.some(p => p.month === cur.month)
  return (
    <div className="card grow dash-card">
      <div className="head"><h3 className="t">Рекомендуемый план добычи · «{f.product_name}»</h3>
        <button className="btn btn-text" onClick={onParams}>Параметры плана</button>
        {f.approved ? <span className="chip ok">Утверждён{f.approved_at ? ` ${dateRu(f.approved_at.slice(0, 10))}` : ''}</span>
          : canApprove ? <button className="btn btn-main" onClick={approve}>Утвердить план</button> : <span className="chip warn">Ждёт утверждения директором</span>}
      </div>
      <table className="t">
        <thead><tr><th>Месяц</th><th>Прогноз продаж</th><th>Остаток на начало</th><th>Рекомендуемая добыча</th><th>Карьеры</th></tr></thead>
        <tbody>
          {hasCurrent && <tr><td><b>{cap(MONTHS[mon(cur.month).getMonth()])}</b></td><td>{num(cur.value)} м³</td><td>{num(f.current_stock)} м³</td><td className="muted">—</td><td className="muted small">текущий месяц: добыча уже идёт, план — со следующего</td></tr>}
          {f.plan!.map(p => {
            const fv = f.forecast!.find(v => v.month === p.month)!
            return (
              <tr key={p.month}>
                <td><b>{cap(MONTHS[mon(p.month).getMonth()])}</b>{mon(p.month).getMonth() === 0 && <div className="sub">{mon(p.month).getFullYear()}</div>}</td>
                <td>{num(p.demand)} м³{fv.contracted > 0 && <div className="sub">по договорам {num(fv.contracted)}</div>}</td>
                <td>{num(p.stock_start)} м³</td>
                <td><b>{num(p.production)} м³</b></td>
                <td>{p.production ? p.quarries.filter(q => q.volume > 0).map(q => `${q.name.replace('Карьер №', 'К')} — ${num(q.volume)}`).join(' · ') : 'добыча не нужна'}
                  {p.notes.length > 0 && <div className={`sub ${p.shortage ? 'warn-t' : ''}`}>{p.notes.join('; ')}</div>}</td>
              </tr>)
          })}
        </tbody>
      </table>
      <div className="muted small">План рассчитан оптимизацией (линейное программирование): прогноз покрывается с запасом на {f.params!.safety_days} дн., остаток не превышает {num(f.capacity)} м³, учитываются производительность карьеров и рабочие смены месяца; при прочих равных — минимум затрат на добычу и хранение.</div>
    </div>
  )
}

function Factors({ f }: { f: ForecastView }) {
  const h = f.history.filter(x => !x.partial)
  const last12 = h.slice(-12).map(x => x.value)
  const ratio = last12.length ? Math.max(...last12) / Math.max(Math.min(...last12), 1) : 0
  const contracted = f.forecast!.reduce((a, b) => a + b.contracted, 0)
  const items: [string, string, string][] = [
    ['∿', 'Сезонность', `летом продажи в ${num(Math.round(ratio * 10) / 10)} раза выше, чем зимой`],
    ['◷', 'История продаж', `${h.length} мес. по дням; тот же период год назад`],
    ['§', 'Договоры и ЭТП', contracted ? `законтрактовано ${num(contracted)} м³ — прогноз не ниже этого объёма` : 'действующих договоров на горизонте нет'],
    ['❄', 'Нерабочие дни', 'морозы ниже −20 °C и весеннее половодье — меньше смен добычи'],
    ['▣', 'Вместимость площадки', `добыча не превышает ${num(f.capacity)} м³ на площадке`],
  ]
  return (
    <div className="card dash-card" style={{ width: 380 }}>
      <h3>Что учитывает модель</h3>
      {items.map(([ico, t, s]) => <div key={t} className="att"><span className="vico warn">{ico}</span><div><b>{t}</b><div className="muted small">{s}</div></div></div>)}
    </div>
  )
}

function Params({ canEdit, onSaved }: { canEdit: boolean; onSaved: () => void }) {
  const qc = useQueryClient()
  const quarries = useQuery({ queryKey: ['quarries'], queryFn: () => api.get<Quarry[]>('/api/quarries') })
  const p = useQuery({ queryKey: ['plan-params'], queryFn: () => api.get<PlanParams>('/api/forecast/params') })
  const [v, setV] = useState<PlanParams | null>(null)
  const [err, setErr] = useState('')
  useEffect(() => { if (p.data) setV(p.data) }, [p.data])
  if (!v) return null
  const name = (id: number) => quarries.data?.find(q => q.id === id)?.name ?? `Карьер ${id}`
  const save = async () => {
    setErr('')
    try { await api.put('/api/forecast/params', v); qc.invalidateQueries({ queryKey: ['plan-params'] }); onSaved() } catch (e) { setErr((e as Error).message) }
  }
  return (
    <div className="card dash-card">
      <div className="head"><h3 className="t">Параметры плана добычи</h3><span className="muted small">{canEdit ? 'Изменения учтутся при следующем построении прогноза' : 'Изменять может директор'}</span></div>
      <div className="grid3">
        <div className="field"><label>Страховой запас, дней продаж</label><input className="input" type="number" disabled={!canEdit} value={v.safety_days} onChange={e => setV({ ...v, safety_days: Number(e.target.value) })} /></div>
        <div className="field"><label>Хранение, ₽ за 1 м³ в месяц</label><input className="input" type="number" disabled={!canEdit} value={v.holding} onChange={e => setV({ ...v, holding: Number(e.target.value) })} /></div>
      </div>
      <table className="t">
        <thead><tr><th>Карьер</th><th>Добыча за смену, м³</th><th>Себестоимость 1 м³, ₽</th></tr></thead>
        <tbody>{v.quarries.map((q, i) => <tr key={q.quarry_id}><td>{name(q.quarry_id)}</td>
          <td><input className="input" type="number" disabled={!canEdit} value={q.cap_per_shift} onChange={e => { const qs = [...v.quarries]; qs[i] = { ...q, cap_per_shift: Number(e.target.value) }; setV({ ...v, quarries: qs }) }} /></td>
          <td><input className="input" type="number" disabled={!canEdit} value={q.cost_m3} onChange={e => { const qs = [...v.quarries]; qs[i] = { ...q, cost_m3: Number(e.target.value) }; setV({ ...v, quarries: qs }) }} /></td></tr>)}</tbody>
      </table>
      <div className="muted small">Значения по умолчанию условные (750 м³ за смену, 120 ₽/м³) — замените данными предприятия. Карьер с меньшей себестоимостью загружается первым.</div>
      {err && <div className="alert err">{err}</div>}
      {canEdit && <button className="btn btn-main" style={{ alignSelf: 'flex-start' }} onClick={save}>Сохранить параметры</button>}
    </div>
  )
}
