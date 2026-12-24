# 인스타 업로더

사진이나 영상을 올리면 AI가 보고 소개글과 해시태그를 써 주고, 인스타그램에 바로 게시하는 웹서비스입니다.

## 사용 흐름

인스타그램 연결 → 사진·영상 올리기 → 자동 생성 → 확인·수정 → 게시

- 이용자는 API 키나 토큰을 입력하지 않습니다. 인스타그램 로그인만 하면 됩니다. (비즈니스/크리에이터 계정 필요)
- 사진(JPG/PNG)과 영상(MP4/MOV, 3초~3분)을 1~10개 올릴 수 있습니다. 영상 1개는 릴스, 2개 이상은 캐러셀로 게시합니다.
- 제품명·가격·말투 등은 선택 입력입니다.

## 개발

```sh
make install
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # 값 채우기
make run       # http://localhost:8501
make test
```

`openai_api_key`와 `demo = true`만 채우면 인스타그램 설정 없이 글 생성까지 시험할 수 있습니다.

운영자 설정과 배포는 [docs/setup.md](docs/setup.md), 기획은 [AGENTS.md](AGENTS.md)를 참고하세요.

## 라이선스

[MIT License](LICENSE)
