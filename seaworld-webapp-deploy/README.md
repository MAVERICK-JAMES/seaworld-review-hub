# SEAWORLD 신사업 통합관리 — Supabase 연동 정적 웹앱 배포 가이드

## 1. 바로 연결해서 보기
1. `index.html`을 브라우저에서 엽니다. (연결 전에도 공개 검증 샘플로 전체 화면이 표시됩니다.)
2. 우측 상단 **`DB 연결`** 버튼을 누르고 Supabase **Project URL**과 **`anon public key`**를 입력해 저장합니다.
3. 상단 배지가 **`Supabase 실시간`**으로 바뀌면 `sectors`, `market_reports`, `invest_reviews`, `diversification_cases`, `fleet_schedules`, `v_dashboard_kpi`에서 실시간으로 데이터를 불러옵니다.

## 2. GitHub Pages / Vercel 정적 배포
- **Vercel:** `index.html`이 들어있는 폴더를 GitHub 저장소에 올린 뒤 Vercel → New Project로 연결하면 빌드 설정 없이 즉시 배포됩니다.
- **GitHub Pages:** 저장소 Settings → Pages → Source를 `main` 브랜치 루트로 지정하면 바로 접속 URL이 발급됩니다.

## 3. 보안 주의사항
- `service_role` 키는 절대 `index.html`이나 공개 저장소에 넣지 마세요.
- **`anon public key`**만 입력하며, 모든 쓰기 작업(`INSERT/UPDATE/DELETE`)은 `schema.sql`의 RLS 정책(`profiles.role IN ('admin','editor')`)으로 보호됩니다.
