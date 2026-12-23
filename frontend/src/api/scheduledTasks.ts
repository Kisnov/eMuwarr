import { api } from './client'
import type { BackgroundRun, RunStarted } from '../types/api'

export interface TaskOption {
  clave: string
  etiqueta: string
  valor: number
  minimo: number
  maximo: number
  // Una línea de aviso bajo el campo; "" si no hace falta. Con rango 0-1 la opción es un interruptor.
  nota: string
}

export interface ScheduledTask {
  task_key: string
  name: string
  description: string
  interval_minutes: number
  min_interval_minutes: number
  // "HH:MM": corre cada día a esa hora (la del servidor, `timezone`). null: cada `interval_minutes`.
  run_at: string | null
  timezone: string
  opciones: TaskOption[]
  manual_allowed: boolean
  enabled: boolean
  last_run_at: string | null
  last_status: string | null
  last_summary: string | null
  next_run_at: string | null
  // A run of it is going on now in the server (the scheduler's or another client's).
  running?: boolean
  // Its last «Ejecutar ahora»; null if none since the server started.
  manual_run?: BackgroundRun<ManualRunResult> | null
}

export interface ManualRunResult {
  status: string
  summary: string
}

export interface TaskRunLogEntry {
  id: number
  name: string
  status: string
  started_at: string | null
  finished_at: string | null
  summary: string | null
  details: string | null
}

export interface TaskRunLogsResponse {
  task_key: string
  logs: TaskRunLogEntry[]
  // La tarea no guarda historial (correría cada pocos minutos): `logs` es solo su última ejecución.
  sin_historial?: boolean
}

export function getScheduledTasks(): Promise<ScheduledTask[]> {
  return api.get<ScheduledTask[]>('/tasks/scheduled')
}

export function updateScheduledTaskSchedule(
  taskKey: string,
  horario: { interval_minutes: number } | { run_at: string },
): Promise<ScheduledTask> {
  return api.put<ScheduledTask>(`/tasks/scheduled/${taskKey}`, horario)
}

export function updateScheduledTaskOptions(taskKey: string, valores: Record<string, number>): Promise<ScheduledTask> {
  return api.put<ScheduledTask>(`/tasks/scheduled/${taskKey}/opciones`, { valores })
}

// Starts it in the server; how it ends comes in the list (`manual_run`).
export function runScheduledTaskNow(taskKey: string): Promise<RunStarted<ManualRunResult>> {
  return api.post<RunStarted<ManualRunResult>>(`/tasks/scheduled/${taskKey}/run`, {})
}

export function getScheduledTaskLogs(taskKey: string, limit = 20): Promise<TaskRunLogsResponse> {
  return api.get<TaskRunLogsResponse>(`/tasks/scheduled/${taskKey}/logs?limit=${limit}`)
}
