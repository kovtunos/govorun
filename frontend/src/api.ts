export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message)
    this.name = 'ApiError'
  }
}

async function responseError(response: Response): Promise<ApiError> {
  let message = `Сервер вернул ошибку ${response.status}.`
  try {
    const body = await response.json()
    if (typeof body.detail === 'string') message = body.detail
    else if (Array.isArray(body.detail)) {
      message = body.detail.map((item: { msg?: string }) => item.msg || 'Некорректные данные').join('; ')
    }
  } catch {
    // A proxy or disconnected server may return a non-JSON response.
  }
  return new ApiError(message, response.status)
}

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      ...options,
      cache: 'no-store',
      headers: { ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...options.headers },
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new Error('Нет связи с локальным сервером. Проверьте, что Говорун запущен.')
  }
  if (!response.ok) throw await responseError(response)
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export async function audioRequest(path: string, options: RequestInit): Promise<Blob | null> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, { ...options, cache: 'no-store' })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new Error('Не удалось получить звук: локальный сервер недоступен.')
  }
  if (!response.ok) throw await responseError(response)
  if (response.status === 204) return null
  return response.blob()
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : 'Не удалось выполнить действие.'
}

export function displayStress(text: string): string {
  return text.replace(/\+([аеёиоуыэюя])/gi, '$1\u0301')
}
