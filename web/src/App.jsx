import { LogOut, RotateCcw } from 'lucide-react'
import { useEffect, useState } from 'react'
import { request } from './api.js'
import Desk from './Desk.jsx'

const sessionUrl = '/api/session/'

export default function App() {
  const [session, setSession] = useState(null)
  const [selected, setSelected] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [sessionReload, setSessionReload] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    request(sessionUrl, { signal: controller.signal }).then(setSession).catch((failure) => {
      if (!controller.signal.aborted) setError(failure.message)
    })
    return () => controller.abort()
  }, [sessionReload])

  async function signIn(data) {
    setBusy(true)
    setError('')
    try {
      const result = await request(sessionUrl, { method: 'POST', data })
      setSession((previous) => ({ ...previous, ...result }))
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  async function signOut() {
    setError('')
    try {
      await request(sessionUrl, { method: 'DELETE' })
      setSession((previous) => ({ ...previous, agent: null }))
      setSelected(null)
    } catch (failure) {
      setError(failure.message)
    }
  }

  return (
    <>
      <header className="topbar">
        <div className="topbar-content">
          <div className="brand"><span className="brand-mark"><RotateCcw size={19} /></span> Refund Desk</div>
          {session?.agent && (
            <div className="agent-menu">
              <span className="avatar" aria-hidden="true">{session.agent.name.slice(0, 2).toUpperCase()}</span>
              {session.demo_agents.length > 0 ? (
                <select
                  aria-label="Switch agent"
                  value={session.agent.username}
                  disabled={busy}
                  onChange={(event) => signIn({ demo_agent: event.target.value })}
                >
                  {!session.demo_agents.some((agent) => agent.username === session.agent.username) && (
                    <option value={session.agent.username}>{session.agent.name}</option>
                  )}
                  {session.demo_agents.map((agent) => (
                    <option key={agent.username} value={agent.username}>{agent.name}</option>
                  ))}
                </select>
              ) : <span>{session.agent.name}</span>}
              <button className="icon-button logout" onClick={signOut} disabled={busy} aria-label="Sign out">
                <LogOut size={17} />
              </button>
            </div>
          )}
        </div>
      </header>
      {session?.agent ? (
        <Desk
          key={session.agent.username} agent={session.agent} selected={selected} onSelect={setSelected}
          sessionError={error}
        />
      ) : (
        <main className="sign-in panel">
          {!session ? (
            <>
              <h1>{error ? 'Couldn’t connect' : 'Connecting…'}</h1>
              {error && <p className="notice error" role="alert">{error}</p>}
              {error && <button className="button" onClick={() => {
                setError('')
                setSessionReload((count) => count + 1)
              }}>Try again</button>}
            </>
          ) : (
            <>
              <h1>Sign in</h1>
              {session.demo_agents.length > 0 ? (
                <div className="demo-agents">
                  <p>Choose a demo agent.</p>
                  {session.demo_agents.map((agent) => (
                    <button className="button primary" key={agent.username} disabled={busy}
                      onClick={() => signIn({ demo_agent: agent.username })}
                    >Continue as {agent.name}</button>
                  ))}
                </div>
              ) : (
                <form className="sign-in-form" onSubmit={(event) => {
                  event.preventDefault()
                  signIn(Object.fromEntries(new FormData(event.currentTarget)))
                }}>
                  <label>Username<input name="username" autoComplete="username" required /></label>
                  <label>Password<input name="password" type="password" autoComplete="current-password" required /></label>
                  <button type="submit" className="button primary" disabled={busy}>Sign in</button>
                </form>
              )}
              {error && <p className="notice error" role="alert">{error}</p>}
            </>
          )}
        </main>
      )}
    </>
  )
}
