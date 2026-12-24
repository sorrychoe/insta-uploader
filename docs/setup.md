# 운영자 설정 가이드

서비스 운영자가 한 번만 하는 작업입니다. 이용자는 이 문서를 볼 필요가 없습니다.

## 1. 키 준비

| 서비스 | 할 일 | secrets 항목 |
|---|---|---|
| OpenAI | API 키 발급, 결제 등록, **월 사용 한도 설정** | `openai_api_key`, `openai_model` |
| Cloudinary | 가입 후 대시보드에서 확인 | `cloud_name`, `cloud_api_key`, `cloud_api_secret` |
| Meta | 아래 2번 | `ig_app_id`, `ig_app_secret`, `redirect_uri` |

## 2. Meta 앱

1. [Meta 개발자 콘솔](https://developers.facebook.com/)에서 앱을 만들고 Instagram 제품을 추가합니다.
2. **API setup with Instagram login**에서 **Instagram 앱 ID**와 시크릿을 확인합니다. Facebook 앱 ID가 아닙니다.
3. Business login 설정의 OAuth redirect URI에 서비스 주소를 등록합니다. `redirect_uri`와 끝의 `/`까지 정확히 같아야 합니다.
4. 권한은 `instagram_business_basic`, `instagram_business_content_publish` 두 가지입니다.

**누가 쓸 수 있나:** 앱 심사 전에는 본인 계정과 앱에 테스터로 등록한 계정으로 시험합니다. 그 밖의 이용자에게 공개하려면 두 권한의 Advanced Access를 위한 앱 심사가 필요합니다.

## 3. 배포 (Streamlit Community Cloud)

1. 저장소를 연결하고 메인 파일을 `app.py`, Python을 3.12로 지정합니다.
2. **Settings → Secrets**에 [secrets.toml.example](../.streamlit/secrets.toml.example) 내용을 채워 넣습니다.
3. `demo`는 `false`로 둡니다. `true`면 누구나 로그인 없이 AI 비용을 쓸 수 있습니다.

## 4. 문제 해결

| 증상 | 확인할 것 |
|---|---|
| "서비스 준비 중입니다" | 화면에 나온 secrets 항목이 비어 있습니다. |
| 연결 버튼을 누르면 인스타그램 오류 화면 | `ig_app_id`가 Instagram 앱 ID인지, `redirect_uri`가 등록값과 같은지 확인합니다. |
| "연결을 완료하지 못했습니다" | 비즈니스/크리에이터 계정인지, 심사 전이라면 테스터인지, `ig_app_secret`이 맞는지 확인합니다. |
| 서버 로그에 `Cloudinary cleanup failed` | 적힌 ID의 파일을 Cloudinary Media Library에서 직접 삭제합니다. |
