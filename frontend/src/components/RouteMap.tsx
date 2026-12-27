import { useEffect, useRef } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import type { Plan } from '../api'

// цвета самосвалов на карте — различимы между собой и с подложкой карты
export const TRUCK_COLORS = ['#E07B24', '#2F6FB2', '#2E8B57', '#8E44AD', '#C0392B', '#16A085', '#B7950B', '#34495E']
export const truckColor = (i: number) => TRUCK_COLORS[i % TRUCK_COLORS.length]

/** Карта маршрутов дня: стоянка и карьеры, точки выгрузки, рейсы «карьер → клиент» цветом самосвала. */
export default function RouteMap({ plan, truckId }: { plan: Plan; truckId: number | null }) {
  const box = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map | null>(null)
  const layer = useRef<L.LayerGroup | null>(null)

  useEffect(() => {
    if (!box.current || map.current) return
    map.current = L.map(box.current, { scrollWheelZoom: false }).setView([53.1, 34.3], 9)
    // префикс без значка флага; обязательная подпись OpenStreetMap остаётся
    map.current.attributionControl.setPrefix('<a href="https://leafletjs.com">Leaflet</a>')
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 18, attribution: '© участники <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
    }).addTo(map.current)
    layer.current = L.layerGroup().addTo(map.current)
    return () => { map.current?.remove(); map.current = null }
  }, [])

  useEffect(() => {
    const m = map.current, g = layer.current
    if (!m || !g) return
    g.clearLayers()
    const order = plan.trucks.map(t => t.id)
    const quarry = new Map(plan.points.filter(p => p.kind === 'quarry').map(p => [p.name, p]))
    const bounds: L.LatLngExpression[] = []
    const stops = new Map<string, { lat: number; lon: number; names: string[]; color: string; m3: number; n: number }>()
    for (const t of plan.trips) {
      if (t.lat == null || t.lon == null || (truckId && t.vehicle_id !== truckId)) continue
      const color = truckColor(order.indexOf(t.vehicle_id ?? 0))
      const q = (t.quarry_name && quarry.get(t.quarry_name)) || plan.points[0]
      L.polyline([[q.lat, q.lon], [t.lat, t.lon]], { color, weight: 3, opacity: 0.75 }).addTo(g)
      const key = `${t.lat},${t.lon}`
      const s = stops.get(key) ?? { lat: t.lat, lon: t.lon, names: [], color, m3: 0, n: 0 }
      if (!s.names.includes(t.client_name)) s.names.push(t.client_name)
      s.m3 += Number(t.planned_m3); s.n += 1
      stops.set(key, s)
      bounds.push([t.lat, t.lon])
    }
    for (const s of stops.values()) {
      L.circleMarker([s.lat, s.lon], { radius: 6 + Math.min(s.n, 6), color: '#fff', weight: 2, fillColor: s.color, fillOpacity: 1 })
        .bindTooltip(`<b>${s.names.join(', ')}</b><br>${s.n} рейс. · ${s.m3} м³`).addTo(g)
    }
    for (const p of plan.points) {
      const html = p.kind === 'base' ? '<div class="pin base">P</div>' : `<div class="pin quarry">${p.name.replace(/\D/g, '')}</div>`
      L.marker([p.lat, p.lon], { icon: L.divIcon({ html, className: '', iconSize: [22, 22], iconAnchor: [11, 11] }) })
        .bindTooltip(p.name).addTo(g)
      bounds.push([p.lat, p.lon])
    }
    if (bounds.length > 1) m.fitBounds(L.latLngBounds(bounds), { padding: [30, 30], maxZoom: 12 })
  }, [plan, truckId])

  return <div ref={box} className="route-map" />
}
