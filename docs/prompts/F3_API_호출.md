화면이 열릴 때 POST /api/conversations로 대화를 만들고,
전송하면 POST /api/conversations/{id}/messages를 호출해서 추천 카드에 실제 응답을 보여줘.
- src/api.js에 fetch 함수를 모아둔다.
- 로딩 중 표시(LLM은 몇 초 걸릴 수 있음), 에러 표시를 넣는다.
- vite.config.js에 /api를 http://localhost:8000으로 넘기는 프록시를 설정한다.
async/await, fetch, 프록시가 왜 필요한지(CORS)를 설명해줘.
브라우저 개발자 도구 Network 탭에서 요청을 확인하는 방법도 알려줘.
