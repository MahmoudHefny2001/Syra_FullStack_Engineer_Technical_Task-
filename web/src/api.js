function csrfToken() {
  return document.cookie.split('; ').find((part) => part.startsWith('csrftoken='))?.split('=')[1]
}

export async function request(url, { method = 'GET', data, signal } = {}) {
  const headers = { Accept: 'application/json' }
  if (method !== 'GET') {
    headers['X-CSRFToken'] = csrfToken() ?? ''
    headers['Content-Type'] = 'application/json'
  }
  const response = await fetch(url, {
    method, headers, credentials: 'same-origin', cache: 'no-store', signal,
    body: data === undefined ? undefined : JSON.stringify(data),
  })
  if (response.status === 204) return null

  const body = response.headers.get('content-type')?.includes('application/json')
    ? await response.json()
    : null
  if (!response.ok) {
    const fieldErrors = body && Object.entries(body).flatMap(([field, errors]) => (
      Array.isArray(errors) ? errors.map((error) => `${field}: ${error}`) : []
    ))
    throw new Error(body?.detail || fieldErrors?.join(' ') || `Request failed (${response.status}).`)
  }
  if (body === null) throw new Error('The server returned an unreadable response.')
  return body
}
