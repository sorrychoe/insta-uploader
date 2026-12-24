"""Streamlit web app. Service keys live in server secrets; users only log in to Instagram."""
from concurrent.futures import ThreadPoolExecutor

import streamlit as st

import ai
import instagram
import media

REQUIRED = ("openai_api_key", "ig_app_id", "ig_app_secret", "redirect_uri", "cloud_name", "cloud_api_key", "cloud_api_secret")

st.set_page_config(page_title="인스타 업로더", page_icon="assets/icon.ico", layout="wide")
state = st.session_state


@st.cache_resource
def executor():
    return ThreadPoolExecutor(max_workers=4)


def load_secrets():
    try:
        return dict(st.secrets)
    except FileNotFoundError:
        return {}


def browser_id():
    """Streamlit's per-browser cookie "2|mask|masked|time"; the mask changes on each request, so undo it."""
    try:
        _, mask, masked, _ = st.context.cookies["_streamlit_xsrf"].strip('"').split("|")
        mask = bytes.fromhex(mask)
        return bytes(byte ^ mask[i % 4] for i, byte in enumerate(bytes.fromhex(masked))).hex()
    except (KeyError, ValueError, IndexError):
        return ""


def login(secrets):
    params = st.query_params.to_dict()
    if "code" in params or "error" in params:
        st.query_params.clear()  # A login code works once; never replay it on refresh.
        if "error" in params:
            st.warning("인스타그램 연결이 취소되었습니다. 다시 연결해 주세요.")
        elif not instagram.valid_state(params.get("state", ""), secrets["ig_app_secret"], browser_id()):
            st.warning("연결 시간이 지났습니다. 아래 버튼으로 다시 연결해 주세요.")
        else:
            try:
                with st.spinner("인스타그램에 연결하는 중"):
                    state.client = instagram.connect(
                        secrets["ig_app_id"], secrets["ig_app_secret"], secrets["redirect_uri"], params["code"])
                st.rerun()
            except ValueError as error:
                st.error(str(error))
    st.write("사진이나 영상을 올리면 AI가 소개글과 해시태그를 쓰고, 인스타그램에 바로 게시합니다.")
    st.link_button("인스타그램 연결하기", instagram.authorize_url(
        secrets["ig_app_id"], secrets["redirect_uri"],
        instagram.make_state(secrets["ig_app_secret"], browser_id())), type="primary")
    st.caption("비즈니스 또는 크리에이터 계정이 필요합니다. 비밀번호는 인스타그램에만 입력하며, 이 서비스에 저장되지 않습니다.")


def prepare_files(files):
    """Convert each file once; Streamlit reruns this script on every interaction."""
    carousel, cache, ready = len(files) > 1, state.get("prepared", {}), {}
    for file in files:
        key = (file.file_id, carousel)
        if key not in cache:
            with st.spinner(f"{file.name} 준비 중"):
                try:
                    cache[key] = media.prepare(file.name, file.getvalue(), carousel)
                except ValueError as error:
                    cache[key] = {"error": str(error)}
        ready[key] = cache[key]
    state.prepared = ready  # Drops files the user removed.
    for file, item in zip(files, ready.values()):
        if "error" in item:
            st.error(f"{file.name}: {item['error']}")
    return list(ready.values())


def reset():
    state.uploader = state.get("uploader", 0) + 1
    for key in ("caption", "hashtags", "result", "prepared", "cuts", "reel"):
        state.pop(key, None)


@st.fragment(run_every=2)
def show_progress():
    job = state.job
    if job["future"].done():
        state.result = job["future"].result()
        state.job = None
        st.rerun()
    st.info(job["progress"] + "… 완료될 때까지 이 창을 열어 두세요.")


def show_result(result):
    if result["status"] == "성공":
        st.success("게시했습니다." + (f"\n\n{result['detail']}" if result["detail"] else ""))
        if result["permalink"]:
            st.link_button("게시물 보기", result["permalink"])
    elif result["status"] == "확인 필요":
        st.warning(result["detail"])
        st.button("올라가지 않았어요, 다시 시도할게요", on_click=lambda: state.pop("result", None))
    else:
        st.error(result["detail"])
    st.button("새 게시물 만들기", on_click=reset)


def upload_source(busy):
    """Returns (items ready to publish, extra facts for the caption)."""
    files = st.file_uploader("사진·영상 1~10개", type=[*media.IMAGE_TYPES, *media.VIDEO_TYPES],
                             accept_multiple_files=True, max_upload_size=200, disabled=busy,
                             key=f"files{state.get('uploader', 0)}",
                             help="영상은 3초~3분. 영상 1개는 릴스로, 2개 이상은 넘겨 보는 게시물로 올라갑니다.")
    if len(files) > 10:
        st.error("한 번에 10개까지 올릴 수 있습니다. 파일을 줄여 주세요.")
        files = []
    if len(files) > 1:
        cover = st.selectbox("첫 번째로 보일 파일", range(len(files)), format_func=lambda i: files[i].name, disabled=busy)
        files = [files[cover], *files[:cover], *files[cover + 1:]]
    items = prepare_files(files)
    for item in items:
        if item.get("kind") == "video":
            st.video(item["data"])
        elif "data" in item:
            st.image(item["data"], width=320)
    return ([] if any("error" in item for item in items) else items), {}


def director_source(secrets, busy):
    """Photo -> filming cards -> one clip per card -> finished reel. Same return value as upload_source."""
    post = state.get("uploader", 0)
    photo = st.file_uploader("옷 사진 1장", type=media.IMAGE_TYPES, max_upload_size=20, disabled=busy, key=f"garment{post}")
    details = {
        "자랑 한마디": st.text_input("이 옷을 한마디로 자랑한다면?", max_chars=100, disabled=busy, key=f"brag{post}"),
        "손님 질문과 답": st.text_area("손님이 자주 묻는 질문과 답", max_chars=300, disabled=busy, key=f"question{post}",
                                 placeholder="예: 비치나요? → 안감이 있어 비치지 않아요"),
    }
    worn = st.radio("촬영 방법", ("직접 입고", "옷걸이·바닥에 놓고"), horizontal=True, disabled=busy, key=f"worn{post}") == "직접 입고"
    if st.button("컷 카드 다시 만들기" if state.get("cuts") else "컷 카드 만들기", disabled=busy or not photo,
                 type="secondary" if state.get("cuts") else "primary"):
        try:
            with st.spinner("AI가 옷을 보고 촬영 순서를 짜고 있습니다"):
                item = media.prepare(photo.name, photo.getvalue(), carousel=False)
                cuts = ai.plan_cuts(item, details, worn, secrets["openai_api_key"], model(secrets))
            state.cuts = {"number": state.get("cuts", {}).get("number", 0) + 1, "cards": cuts}
        except ValueError as error:
            st.error(str(error))
    if not state.get("cuts"):
        return [], details

    cards = state.cuts["cards"]
    st.info("휴대폰을 **세로로** 들고, 밝은 곳에서 한 컷에 **5초 정도씩** 따로 찍어 주세요. 얼굴과 말소리는 필요 없습니다.")
    with st.expander("컷 카드 복사해 두기"):
        st.code("\n\n".join(f"{i}. {card['title']}\n{card['instruction']}" for i, card in enumerate(cards, 1)),
                language=None, wrap_lines=True)
    clips, subtitles = [], []
    for index, card in enumerate(cards):
        with st.container(border=True):
            st.markdown(f"**{index + 1}. {card['title']}** · {card['seconds']}초 사용")
            st.text(card["instruction"])
            clips.append(st.file_uploader(f"{index + 1}번 영상", type=media.VIDEO_TYPES, max_upload_size=200, disabled=busy,
                                          key=f"clip{post}-{index}", label_visibility="collapsed"))
            subtitles.append(st.text_input("자막 (비우면 넣지 않음)", value=card["subtitle"], max_chars=ai.MAX_SUBTITLE,
                                           disabled=busy, key=f"subtitle{state.cuts['number']}-{index}"))
    missing = [str(index) for index, file in enumerate(clips, 1) if file is None]
    if missing:
        st.caption(f"남은 컷: {', '.join(missing)}번")
    key = None if missing else (tuple(file.file_id for file in clips), tuple(subtitles))
    if st.button("릴스 만들기", type="primary", disabled=busy or bool(missing)):
        try:
            with st.spinner("컷을 이어 붙이고 자막을 넣고 있습니다"):
                state.reel = {"key": key, "item": media.assemble_reel(
                    [(file.getvalue(), text, card["seconds"]) for file, text, card in zip(clips, subtitles, cards)])}
        except ValueError as error:
            st.error(str(error))
    reel = state.get("reel")
    if not reel:
        return [], details
    if reel["key"] != key:
        st.warning("영상이나 자막이 바뀌었습니다. 릴스를 다시 만들어 주세요.")
        return [], details
    st.video(reel["item"]["data"])
    st.download_button("영상 저장하기", reel["item"]["data"], "reel.mp4", "video/mp4", on_click="ignore")
    st.caption("여기서 게시하면 음악 없이 올라갑니다. 음악을 넣으려면 영상을 저장한 뒤 인스타그램 앱에서 올려 주세요.")
    return [reel["item"]], details


def model(secrets):
    return secrets.get("openai_model") or "gpt-4.1-mini"


def editor(secrets, client):
    if state.get("job") and "future" not in state.job:
        state.job = None  # Interrupted before anything was submitted.
    busy = bool(state.get("job"))
    guided = st.radio("만드는 방법", ("컷 따라 릴스 만들기", "사진·영상 올리기"), horizontal=True, disabled=busy, key="mode",
                      help="옷 사진 1장을 올리면 무엇을 어떻게 찍을지 알려 드리고, 찍은 영상을 릴스로 이어 붙입니다.") == "컷 따라 릴스 만들기"
    left, right = st.columns(2, gap="large")
    with left:
        items, facts = director_source(secrets, busy) if guided else upload_source(busy)
    ready = bool(items)
    with right:
        with st.expander("AI에게 알려줄 내용 (선택)"):
            details = {
                **facts,
                "제품명": st.text_input("제품명", disabled=busy),
                "가격": st.text_input("가격", disabled=busy),
                "강조할 점": st.text_area("강조할 점", placeholder="예: 이번 주까지 무료 배송", disabled=busy),
                "말투": st.selectbox("말투", ai.TONES, disabled=busy),
                "fixed_hashtags": st.text_input("꼭 넣을 해시태그", placeholder="#우리브랜드", disabled=busy),
            }
        label = "다시 생성" if state.get("caption") else "소개글·해시태그 자동 생성"
        if st.button(label, type="secondary" if state.get("caption") else "primary", disabled=busy or not ready):
            try:
                with st.spinner("AI가 사진·영상을 보고 글을 쓰고 있습니다"):
                    result = ai.generate(items, details, secrets["openai_api_key"], model(secrets))
                state.caption, state.hashtags = result["caption"], " ".join(result["hashtags"])
                st.rerun()
            except ValueError as error:
                st.error(str(error))
        caption = st.text_area("소개글", key="caption", height=300, disabled=busy)
        hashtags = st.text_area("해시태그", key="hashtags", disabled=busy)
        text, valid = "", False
        try:
            text = ai.assemble_caption(caption, hashtags)
            if text:
                st.caption(f"글자수 {len(text):,}/2,200 · 해시태그 {len(ai.TAG_PATTERN.findall(text))}/30")
                ai.validate_caption(text)
                valid = True
        except ValueError as error:
            st.error(str(error))
        if busy:
            show_progress()
            return
        if state.get("result"):
            show_result(state.result)
            if state.result["status"] != "실패":
                return  # Already (or possibly) published: do not offer the same post again.
        if client is None:
            st.info("체험 모드에서는 게시할 수 없습니다.")
        elif st.button(f"@{client.username}에 게시하기", type="primary", disabled=not (ready and valid)):
            # The thread survives Streamlit reruns and closed tabs, so a post is never cut off midway.
            state.pop("result", None)
            job = {"progress": "게시 준비 중"}
            state.job = job
            host = media.Cloudinary(secrets["cloud_name"], secrets["cloud_api_key"], secrets["cloud_api_secret"])
            job["future"] = executor().submit(
                instagram.upload_post, client, host, items, text, lambda message: job.update(progress=message))
            st.rerun()


def main():
    st.title("인스타 업로더")
    secrets = load_secrets()
    demo = secrets.get("demo") is True
    missing = [key for key in (REQUIRED[:1] if demo else REQUIRED) if not secrets.get(key)]
    if missing:
        st.error("서비스 준비 중입니다. 운영자는 서버 secrets에 다음 값을 채워 주세요: " + ", ".join(missing))
        return
    client = state.get("client")
    if client is None and not demo:
        login(secrets)
        return
    if client:
        with st.sidebar:
            st.write(f"@{client.username} 연결됨")
            if st.button("연결 해제", disabled=bool(state.get("job"))):
                state.clear()
                st.rerun()
            if st.button("최근 게시물 보기"):
                try:
                    for post in client.recent():
                        title = (post.get("caption") or "(글 없음)").splitlines()[0][:30]
                        st.link_button(f"{post.get('timestamp', '')[:10]} {title}", post["permalink"])
                except ValueError as error:
                    st.error(str(error))
    editor(secrets, client)


main()
