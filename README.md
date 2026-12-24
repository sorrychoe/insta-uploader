# 인스타 업로더

의류 쇼핑몰 사장님이 휴대폰만으로 상품 릴스를 만들어 인스타그램에 올리는 웹서비스입니다.

## 사용 흐름

- **컷 따라 릴스 만들기:** 옷 사진 1장 올리기 → AI가 알려주는 컷 5개 촬영 → 자막 넣은 릴스 자동 완성 → **영상 저장** 또는 소개글·해시태그와 함께 바로 게시
- **사진·영상 올리기:** 이미 있는 사진·영상 1~10개 올리기 → 소개글·해시태그 생성 → 게시

영상을 만들고 저장하는 데는 아무 키도 필요 없습니다. 바로 게시할 때만 본인의 인스타그램 액세스 토큰을 입력합니다. (비즈니스/크리에이터 계정 필요) OpenAI와 Cloudinary 키는 운영자가 서버에 설정합니다.

## 개발

```sh
make install
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # 값 채우기
make run       # http://localhost:8501
make test
```

`openai_api_key`만 채우면 게시를 뺀 모든 기능을 쓸 수 있습니다.

토큰 발급, 운영자 설정과 배포는 [docs/setup.md](docs/setup.md), 기획은 [CLAUDE.md](CLAUDE.md)를 참고하세요.

## 라이선스

[MIT License](LICENSE). 자막 글꼴 나눔스퀘어라운드는 [SIL Open Font License](assets/NanumSquareRoundB-LICENSE.txt)를 따릅니다.
