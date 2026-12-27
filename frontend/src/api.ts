// Обращения к серверу. Токен хранится в localStorage и передаётся в заголовке Authorization.
const TOKEN_KEY = 'nedro_token'

export const token = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message) }
}

async function request<T>(method: string, url: string, body?: unknown, form = false): Promise<T> {
  const headers: Record<string, string> = {}
  const t = token.get()
  if (t) headers.Authorization = `Bearer ${t}`
  let payload: BodyInit | undefined
  if (form) { payload = new URLSearchParams(body as Record<string, string>) }
  else if (body !== undefined) { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body) }
  const res = await fetch(url, { method, headers, body: payload })
  if (res.status === 401 && !url.endsWith('/login')) { token.clear(); window.location.href = '/login' }
  if (!res.ok) {
    let msg = 'Ошибка сервера'
    try {
      const j = await res.json()
      msg = typeof j.detail === 'string' ? j.detail : (j.detail?.[0]?.msg ?? msg)
    } catch { /* ответ не JSON */ }
    throw new ApiError(res.status, msg)
  }
  return res.status === 204 ? (undefined as T) : res.json()
}

export const api = {
  get: <T,>(url: string, params?: Record<string, unknown>) => {
    const q = params ? '?' + new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '').map(([k, v]) => [k, String(v)])) : ''
    return request<T>('GET', url + q)
  },
  post: <T,>(url: string, body?: unknown) => request<T>('POST', url, body),
  put: <T,>(url: string, body?: unknown) => request<T>('PUT', url, body),
  login: (username: string, password: string) =>
    request<{ access_token: string }>('POST', '/api/auth/login', { username, password }, true),
}

// ── типы ответов сервера
export type Role = 'director' | 'manager' | 'accountant' | 'lawyer' | 'mechanic' | 'driver' | 'admin'
export interface User { id: number; login: string; full_name: string; role: Role }
export interface Product { id: number; name: string; price_m3: string }
export interface Address { id: number; address: string; distance_km: string; heavy_restricted: boolean }
export interface Client { id: number; name: string; inn: string | null; client_type: string; phone: string | null; addresses: Address[] }
export type OrderStatus = 'new' | 'awaiting_payment' | 'planning' | 'in_delivery' | 'shipped' | 'done' | 'cancelled'
export interface Order {
  id: number; number: string; client_id: number; client_name: string; product_id: number; product_name: string
  volume_m3: string; method: 'delivery' | 'pickup'; address: string | null; distance_km: string | null
  desired_date: string | null; price_m3: string; delivery_m3: string; amount: string; vat: string; vat_rate: string
  source: 'phone' | 'etp'; procurement_no: string | null; contract_number: string | null; status: OrderStatus; created_at: string
}
export interface OrdersPage { items: Order[]; total: number; counts: Partial<Record<OrderStatus, number>> }
export interface Quote {
  distance_km: string | null; price_m3: string; delivery_m3: string; unit_total: string; amount: string; vat: string
  vat_rate: string; tariff_steps: number; site_name: string; available_m3: string; enough: boolean; trips_needed: number
}
export interface Site { id: number; name: string; product_name: string; capacity_m3: string; volume_m3: string; fill_pct: number }
export interface Quarry { id: number; name: string; site_id: number }
export interface ProductionRow { id: number; shift_date: string; quarry_name: string; product_name: string; volume_m3: string; author: string | null }

export type TripStatus = 'planned' | 'en_route' | 'delivered' | 'cancelled'
export interface Trip {
  id: number; seq: number; order_id: number; order_number: string; client_name: string; client_phone: string | null
  address: string | null; heavy_restricted: boolean; product_name: string; quarry_name: string | null
  vehicle_id: number | null; vehicle_name: string | null; driver_name: string | null
  planned_m3: string; actual_m3: string | null; distance_km: string | null; status: TripStatus
  loaded_at: string | null; delivered_at: string | null
  wait_minutes: number; wait_reason: string | null; waiting_until: string | null
  lat: number | null; lon: number | null
}
export interface Truck { id: number; name: string; driver_name: string | null; status: string }
export interface Plan {
  id: number; plan_date: string; status: 'draft' | 'approved'; total_km: string | null; trips: Trip[]; trucks: Truck[]
  unplanned: { order_id: number; order_number: string; client_name: string; volume_m3: string; trips: number }[]; orders_count: number; blocked: number[]
  algorithm: 'optimal' | 'baseline' | null
  stats: { optimal: PlanSummary | null; baseline: PlanSummary; params: RouteParams; distance: string; jobs: number; jobs_m3: number } | null
  points: { kind: 'base' | 'quarry'; name: string; lat: number; lon: number }[]
}
export interface PlanSummary {
  algorithm: string; trips: number; m3: number; km: number; hours: number; utilization: number; fuel_l: number; fuel_rub: number
  dropped: number; dropped_m3: number; overdue_left: number; solve_ms: number; max_hours: number; min_hours: number
}
export interface RouteParams { speed_kmh: number; shift_h: number; load_min: number; unload_min: number; fuel_l100: number; fuel_price: number; time_limit_s: number }
export interface DriverDay { driver_name: string; vehicle_name: string | null; vehicle_model: string | null; plan_date: string; trips: Trip[] }

export const patch = <T,>(url: string, body?: unknown) => request<T>('PATCH', url, body)

export interface Maintenance { id: number; kind: string; description: string | null; started_at: string; planned_end: string | null; finished_at: string | null; mechanic: string | null }
export interface Vehicle {
  id: number; kind: 'dump_truck' | 'excavator' | 'loader'; name: string; model: string; reg_number: string | null
  capacity_m3: string; status: 'on_line' | 'maintenance' | 'repair'; odometer_km: number; engine_hours: number
  counter_unit: string; service_interval: number; service_left: number; service_soon: boolean
  driver_id: number | null; driver_name: string | null; current: Maintenance | null; history: Maintenance[]
}
export interface DriverShort { id: number; full_name: string; vehicle_name: string | null }

// ── договоры, лицензии, документы, реквизиты (этап 4)
export type ContractStatus = 'active' | 'expiring' | 'finished' | 'not_started'
export interface Contract {
  id: number; number: string; client_id: number; client_name: string; product_id: number; product_name: string
  volume_m3: string; price_m3: string; amount: string; shipped_m3: string; date_from: string; date_to: string
  signed_date: string | null; procurement_no: string | null; method: 'delivery' | 'pickup'; address_id: number | null
  address: string | null; payment_terms: string | null; status: ContractStatus; days_left: number
}
export interface Obligation { id: number; title: string; due_date: string; done_on: string | null; status: 'done' | 'overdue' | 'soon' | 'planned'; days_left: number }
export interface License {
  id: number; quarry_ids: number[]; quarry_names: string[]; number: string; valid_to: string; status: 'ok' | 'warn' | 'expired'; days_left: number
  kind: 'geology' | 'mining'; kind_ru: string; area_name: string | null; location: string | null; resources_m3: string | null
  registered_on: string | null; obligations: Obligation[]
}
export type DocKind = 'invoice' | 'waybill' | 'upd'
export interface Doc {
  id: number; kind: DocKind; number: string; doc_date: string; order_id: number; order_number: string; client_name: string
  trip_id: number | null; volume_m3: string | null; amount: string; vat: string; paid_amount: string; paid_at: string | null
  payment: 'paid' | 'partial' | 'unpaid' | 'none'
}
export interface DocsPage { items: Doc[]; total: number; counts: Partial<Record<DocKind, number>>; month_issued: string; month_paid: string; month_unpaid: string; unpaid_count: number }
export interface Company {
  name: string; short_name: string; inn: string; kpp: string; ogrn: string; address: string; phone: string; email: string
  bank: string; bik: string; corr_account: string; account: string; director: string; director_gen: string; accountant: string
  loading_address: string; invoice_due_days: string
}
export interface Tariffs { delivery_step_km: string; delivery_step_price: string; vat_rate: string; truck_capacity_m3: string; prices: Record<string, string> }

// открыть PDF с сервера (с токеном) в новой вкладке или скачать файл
export async function openFile(url: string, download?: string) {
  const res = await fetch(url, { headers: { Authorization: `Bearer ${token.get()}` } })
  if (!res.ok) throw new ApiError(res.status, 'Не удалось получить файл')
  const href = URL.createObjectURL(await res.blob())
  if (download) { const a = document.createElement('a'); a.href = href; a.download = download; a.click() }
  else window.open(href, '_blank')
  setTimeout(() => URL.revokeObjectURL(href), 60000)
}

// ── панель «Обзор» (этап 5)
export interface Attention { level: 'err' | 'warn'; title: string; text: string; link: string }
export interface Dashboard {
  date: string
  today: { plan_status: 'draft' | 'approved' | null; trips_total: number; planned: number; en_route: number; delivered: number; waiting: number; done_pct: number; km: number; avg_trip_min: number | null; shipped_m3: number }
  attention: Attention[]
  big_order: null | { id: number; number: string; client_name: string; product_name: string; volume_m3: number; shipped_m3: number; shipped_pct: number
    contract_number: string | null; contract_volume: number | null; procurement_no: string | null; address: string | null; distance_km: number | null
    desired_date: string | null; status: OrderStatus; trips_left: number; amount: number; paid_pct: number }
  stock: { sites: { name: string; product_name: string; volume_m3: number; capacity_m3: number; fill_pct: number }[]; produced_today: number }
  sales: { month: string; label: string; volume_m3: number; partial: boolean }[]
  forecast: null | { month: string; plan_m3: number; value_m3: number; model: string; mape: number | null; values: { month: string; label: string; value_m3: number }[] }
  orders_month: { total: number; groups: { key: 'done' | 'in_work' | 'new' | 'cancelled'; count: number; pct: number }[] }
  production_week: { days: { date: string; volume_m3: number }[]; total: number; change_pct: number | null }
  fleet: { kinds: { kind: string; label: string; total: number; working: number }[]; off: { id: number; name: string; status: string; until: string | null }[] }
  next_day: { date: string; orders: number; trucks: number; plan_status: 'draft' | 'approved' | null }
}
export interface Sidebar { today: { delivered: number; trips_total: number; km: number; shipped_m3: number }; badges: { orders: number; fleet: number } }

// ── прогноз спроса и план добычи (этап 7)
export type ModelKey = 'naive' | 'sarima' | 'catboost' | 'ensemble'
export interface ForecastView {
  product_id: number; product_name: string; capacity: number; current_stock: number; id: number | null
  history: { month: string; value: number; partial: boolean }[]
  created_at?: string; approved?: boolean; approved_at?: string | null; horizon?: number; auto?: boolean
  chosen?: ModelKey; chosen_ru?: string; start_stock?: number; params?: { safety_days: number; holding: number }
  models?: { key: ModelKey; name: string; mae: number; mape: number; n: number }[]
  forecast?: { month: string; value: number; lower: number; upper: number; plan: number | null; contracted: number; models: Record<ModelKey, number> }[]
  plan?: { month: string; demand: number; stock_start: number; production: number; stock_end: number; shortage: number; notes: string[]; quarries: { id: number; name: string; volume: number }[] }[]
}
export interface PlanParams { safety_days: number; holding: number; quarries: { quarry_id: number; cap_per_shift: number; cost_m3: number }[] }

// ── клиенты (этап 9)
export type ClientType = 'road' | 'construction' | 'concrete' | 'private' | 'other'
export interface ClientRow {
  id: number; name: string; inn: string | null; client_type: ClientType; phone: string | null; addresses_count: number
  orders_count: number; volume_year_m3: string; last_order: string | null; active_contracts: number; debt: string
}
export interface ClientCard extends ClientRow {
  kpp: string | null; email: string | null; legal_address: string | null; addresses: Address[]
  orders: { id: number; number: string | null; created: string; volume_m3: string; method: 'delivery' | 'pickup'; status: OrderStatus; amount: string }[]
  contracts: { id: number; number: string; date_to: string; volume_m3: number; shipped_m3: number }[]
}
