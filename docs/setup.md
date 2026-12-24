# 설정 가이드

## 이용자: 인스타그램 토큰 받기

영상을 만들고 저장하는 데는 필요 없습니다. 서비스에서 인스타그램으로 **바로 올릴 때만** 준비하세요.

1. 인스타그램 앱 설정에서 **비즈니스** 또는 **크리에이터** 계정으로 전환합니다.
2. [Meta 개발자 콘솔](https://developers.facebook.com/)에서 앱을 만들고 **Instagram** 제품을 추가합니다.
3. **API setup with Instagram login**에서 내 인스타그램 계정을 추가합니다. Facebook Login용 토큰은 쓸 수 없습니다.
4. `instagram_business_basic`, `instagram_business_content_publish` 권한으로 토큰을 생성해 복사합니다.
5. 영상과 글을 확인한 뒤 아래쪽 토큰 칸에 붙여 넣고 **연결하기**를 누릅니다. 계정 이름을 확인하고 **게시하기**를 누르면 올라갑니다.

- 토큰은 비밀번호와 같습니다. 다른 사람에게 보내지 마세요.
- 서비스는 토큰을 저장하지 않으므로 새로고침하면 다시 입력해야 합니다. 비밀번호 관리 앱에 보관해 두면 편합니다.
- 장기 토큰은 60일이 지나면 만료됩니다. 만료되면 4번부터 다시 합니다.

## 운영자: 서버 설정

| 서비스 | 할 일 | secrets 항목 |
|---|---|---|
| OpenAI | API 키 발급, 결제 등록, **월 사용 한도 설정** | `openai_api_key`, `openai_model` |
| 접속 코드 | 이용자에게 알려줄 코드를 정함. **인터넷에 공개하면 필수** | `access_code` |
| Cloudinary (바로 올리기에만 필요) | 가입 후 대시보드에서 확인 | `cloud_name`, `cloud_api_key`, `cloud_api_secret` |

### 배포 (Streamlit Community Cloud)

1. 저장소를 연결하고 메인 파일을 `app.py`, Python을 3.12로 지정합니다.
2. **Settings → Secrets**에 [secrets.toml.example](../.streamlit/secrets.toml.example) 내용을 채워 넣습니다.
3. `access_code`를 꼭 채웁니다. 비워 두면 주소를 아는 누구나 AI 비용을 쓸 수 있습니다.

이용자가 토큰과 접속 코드를 입력하므로 반드시 **HTTPS 주소**로만 공개하세요.

## 문제 해결

| 증상 | 확인할 것 |
|---|---|
| "서비스 준비 중입니다" | `openai_api_key`가 비어 있습니다. |
| 토큰 입력칸이 보이지 않음 | 올릴 영상이 아직 없거나, Cloudinary 항목이 비어 있습니다. |
| "토큰이 만료되었거나 올바르지 않습니다" | 전체를 복사했는지, Instagram Login용 토큰인지 확인하고 새로 발급합니다. |
| "토큰에 필요한 권한이 없습니다" | 위 두 권한을 모두 포함해 다시 발급합니다. |
| 서버 로그에 `Cloudinary cleanup failed` | 적힌 ID의 파일을 Cloudinary Media Library에서 직접 삭제합니다. |
