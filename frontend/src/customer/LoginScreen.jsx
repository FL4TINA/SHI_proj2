import { useState } from 'react'
import { login } from './customerApi.js'

// 로그인 화면: 로고·제목 → 이메일·비밀번호 → [로그인] → [게스트로 시작]
// 회원가입은 없다 (시연 계정만, backend/data/demo_accounts.json).
// onLogin({type: 'customer', token, customer}), onGuest()
function LoginScreen({ onLogin, onGuest, notice }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  // form의 submit이라 입력칸에서 Enter를 눌러도 로그인된다
  async function handleSubmit(event) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      const result = await login(email.trim(), password)
      onLogin({ type: 'customer', token: result.token, customer: result.customer })
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }

  return (
    <div className="cx-start-box cx-login-box">
      <div className="cx-brand">
        <span className="cx-logo" aria-hidden="true">T</span>
        <h1 className="cx-title">TOCR 문의 도우미</h1>
        <p className="cx-sub">로그인하면 지난 문의 기록을 다시 볼 수 있어요</p>
      </div>
      <form className="cx-login-form" onSubmit={handleSubmit}>
        <label className="cx-field">
          <span>이메일</span>
          <input
            type="email"
            autoComplete="username"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            required
          />
        </label>
        <label className="cx-field">
          <span>비밀번호</span>
          <input
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            required
          />
        </label>
        {(error || notice) && (
          <p className="cx-error" role="alert">
            {error || notice}
          </p>
        )}
        <button type="submit" className="cx-primary" disabled={busy}>
          {busy ? '로그인 중…' : '로그인'}
        </button>
      </form>
      <div className="cx-divider">
        <span>또는</span>
      </div>
      <button type="button" className="cx-secondary" onClick={onGuest}>
        게스트로 시작
      </button>
      <p className="cx-login-note">게스트로 한 문의는 기록이 남지 않아 다시 볼 수 없어요</p>
    </div>
  )
}

export default LoginScreen
