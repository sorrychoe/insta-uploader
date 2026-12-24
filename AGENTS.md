# AGENTS.md — 인스타 업로더 웹서비스 기획서

## 1. 개요

| 항목 | 내용 |
|---|---|
| 목적 | 사진·영상만 올리면 AI가 소개글·해시태그를 쓰고 인스타그램에 게시 |
| 사용자 | 스마트스토어 사장님 (비개발자) |
| 플랫폼 | 웹 (Streamlit, 임시 선택) |
| 원칙 | **이용자에게 API 키·토큰을 요구하지 않는다.** 이용자가 하는 설정은 인스타그램 로그인뿐 |

- **제외**: 예약 게시, 스토리, 댓글 관리, 스마트스토어 상품 연동, 게시 기록 DB, 영상 음성 인식

## 2. 구조

```
app.py                 # Streamlit 화면, 세션, 게시 작업 스레드
ai.py                  # OpenAI 호출, 프롬프트, 캡션·해시태그 검증
instagram.py           # OAuth 로그인, 컨테이너 생성/폴링/게시
media.py               # 사진·영상 변환, 장면 추출, Cloudinary 임시 호스팅
.streamlit/            # config.toml, secrets.toml.example
tests/test_core.py     # 오프라인 테스트
```

기술: Python 3.12, Streamlit, Pillow, imageio-ffmpeg(ffmpeg 포함), OpenAI SDK, requests

## 3. 기능 명세

### 로그인
- Instagram API with Instagram Login. 앱 키는 서버 secrets, 이용자 토큰은 **세션 메모리에만** 둔다. 새로고침하면 다시 연결한다.
- OAuth `state`는 서명·1시간 만료·브라우저 쿠키 결합. 로그인이 AI 비용을 막는 관문이기도 하다.

### 사진·영상
- JPG/PNG, MP4/MOV 합쳐 1~10개, 파일당 200MB
- 사진: JPEG, 4:5~1.91:1(흰 여백, 자르지 않음), 긴 변 1440px, 8MB 이하
- 영상: 3초~3분, H.264/AAC MP4, 최대 1080px 폭, 30fps, 4Mbps 이하 (Cloudinary 무료 한도 100MB)
- 영상 1개는 `REELS`, 2개 이상은 `CAROUSEL`이며 모두 정사각형으로 맞춘다.

### AI 생성
- 모든 사진과 영상 장면(단독 6장, 캐러셀은 영상당 2장)을 보내 Structured Outputs로 `caption`, `hashtags`를 받는다.
- 제품명·가격·강조할 점·말투·고정 해시태그는 선택 입력
- 보이지도 입력되지도 않은 사실은 쓰지 않는다. 과장·허위 광고 금지
- 해시태그 15~25개, 고정 태그 포함 최대 30개. 전체 2,200자 이내
- AI 태그는 관대하게 정리하고, 사람이 입력한 태그는 엄격하게 검사한다.

### 게시
1. 한도 확인 → Cloudinary 업로드 → 컨테이너 생성 → `FINISHED` 대기(사진 60초, 영상 300초) → 게시 → 링크 조회 → 임시 파일 삭제
2. 게시 요청은 **절대 자동 재시도하지 않는다.** 응답이 끊기면 "확인 필요"로 알린다.
3. Streamlit 재실행이 게시를 끊지 않도록 별도 스레드에서 실행한다. 스레드 안에서 `st.*`를 호출하지 않는다.

## 4. 개발 규칙

- 파일 수 최소화, 위 구조 유지. 불필요한 추상화 금지
- 비밀값·토큰은 코드·로그·화면에 남기지 않는다. 외부 오류 원문도 표시하지 않는다.
- 이용자에게 보일 오류는 `ValueError`에 쉬운 한국어로 담는다.
- 업로드 파일은 신뢰하지 않는다. ffmpeg 입력은 `-f mov`와 `-protocol_whitelist file`로 고정한다.
- 외부 API 호출은 `ai.py`, `instagram.py`, `media.py`에만 둔다.

## 5. 공개 전 할 일

- Meta 앱 심사 (테스터 외 이용자)
- 이용자별 AI 생성 횟수 제한
- 개인정보 처리방침 (사진·영상이 OpenAI와 Cloudinary로 전송됨)
