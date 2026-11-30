import { useEffect, useState } from 'react'
import { request } from './api.js'

export default function useResource(path) {
  const [snapshot, setSnapshot] = useState(null)
  const [version, setVersion] = useState(0)

  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    let timer

    async function refresh() {
      try {
        const data = await request(path, { signal: controller.signal })
        if (!controller.signal.aborted) setSnapshot({ path, data, error: '' })
      } catch (error) {
        if (!controller.signal.aborted) {
          setSnapshot((previous) => ({
            path, data: previous?.path === path ? previous.data : null, error: error.message,
          }))
        }
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(refresh, 2000)
      }
    }

    refresh()
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [path, version])

  return {
    data: snapshot?.path === path ? snapshot?.data : null,
    error: snapshot?.path === path ? snapshot?.error : '',
    refresh: () => setVersion((previous) => previous + 1),
    publish: (data) => {
      setSnapshot({ path, data, error: '' })
      setVersion((previous) => previous + 1)
    },
  }
}
