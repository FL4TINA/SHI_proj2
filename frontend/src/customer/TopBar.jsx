// 고객 화면 위쪽 줄 (오른쪽): 로그인 상태 · [로그아웃]/[로그인] · [관리자 모드]
// session: 로그인 상태(session.js) 또는 null(로그인 화면), onLogout(): 로그인 화면으로 (게스트의 [로그인]도 같다)
// [관리자 모드]는 사장님 화면(/)으로 보내기만 한다. 배포본은 nginx 비밀번호 창이 뜬다 (관리자 로그인 화면은 따로 없음)
function TopBar({ session, onLogout }) {
  return (
    <nav className="cx-topbar" aria-label="계정">
      {session?.type === 'customer' && (
        <>
          <span className="cx-topbar-who">{session.customer.name}님</span>
          <button type="button" className="cx-topbar-link" onClick={onLogout}>
            로그아웃
          </button>
        </>
      )}
      {session?.type === 'guest' && (
        <>
          <span className="cx-topbar-who">게스트</span>
          <button type="button" className="cx-topbar-link" onClick={onLogout}>
            로그인
          </button>
        </>
      )}
      <a className="cx-topbar-admin" href="/">
        관리자 모드
      </a>
    </nav>
  )
}

export default TopBar
