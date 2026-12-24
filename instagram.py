"""Instagram Login (OAuth) and publishing; the publish request is never automatically retried."""
import hashlib
import hmac
import re
import time
import uuid
from urllib.parse import urlencode

import requests

from ai import validate_caption

GRAPH = "https://graph.instagram.com"
VERSION = "v27.0"
SCOPES = "instagram_business_basic,instagram_business_content_publish"
STATE_SECONDS = 3600


class InstagramError(ValueError):
    pass


class PublishUncertain(InstagramError):
    pass


def make_state(secret, browser, now=None):
    """Signed, expiring and tied to one browser, so nobody can log a user into someone else's account."""
    issued = str(int(now or time.time()))
    return f"{issued}.{hmac.new(secret.encode(), f'{issued}.{browser}'.encode(), hashlib.sha256).hexdigest()}"


def valid_state(state, secret, browser):
    issued = state.partition(".")[0]
    return (issued.isdecimal() and issued.isascii() and 0 <= time.time() - int(issued) <= STATE_SECONDS
            and hmac.compare_digest(state.encode(), make_state(secret, browser, int(issued)).encode()))


def authorize_url(app_id, redirect_uri, state):
    return "https://www.instagram.com/oauth/authorize?" + urlencode({
        "client_id": app_id, "redirect_uri": redirect_uri, "response_type": "code",
        "scope": SCOPES, "state": state})


def unwrap(payload):
    """Meta documents some responses as {"data": [{...}]} and returns others flat."""
    data = payload.get("data", payload)
    return data[0] if isinstance(data, list) else data


def connect(app_id, app_secret, redirect_uri, code):
    """Exchange a login code for a ready client. Tokens never leave server memory."""
    try:
        response = requests.post("https://api.instagram.com/oauth/access_token", timeout=30, data={
            "client_id": app_id, "client_secret": app_secret, "grant_type": "authorization_code",
            "redirect_uri": redirect_uri, "code": code.removesuffix("#_")})
        response.raise_for_status()
        short = unwrap(response.json())["access_token"]
        # The short token lasts one hour; the exchanged one outlives any browser session.
        response = requests.get(f"{GRAPH}/access_token", timeout=30, params={
            "grant_type": "ig_exchange_token", "client_secret": app_secret, "access_token": short})
        response.raise_for_status()
        token = response.json()["access_token"]
        response = requests.get(f"{GRAPH}/{VERSION}/me", timeout=30, params={"fields": "user_id,username"},
                                headers={"Authorization": f"Bearer {token}"})
        response.raise_for_status()
        account = unwrap(response.json())
        return Instagram(str(account["user_id"]), token, account["username"])
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise InstagramError("인스타그램 연결을 완료하지 못했습니다. 비즈니스 또는 크리에이터 계정인지 확인한 뒤 다시 연결해 주세요.") from None


class Instagram:
    def __init__(self, user_id, token, username=""):
        self.user_id, self.token, self.username = user_id, token, username

    def request(self, method, path, timeout=30, **parameters):
        publishing = path.endswith("/media_publish")
        try:
            response = requests.request(
                method, f"{GRAPH}/{VERSION}/{path}",
                headers={"Authorization": f"Bearer {self.token}"},
                **({"params": parameters} if method == "GET" else {"data": parameters}),
                timeout=timeout,
            )
            if publishing and response.status_code >= 500:
                raise PublishUncertain("게시 결과를 확인하지 못했습니다.")
            payload = response.json()
        except (requests.RequestException, ValueError) as error:
            if isinstance(error, PublishUncertain):
                raise
            kind = PublishUncertain if publishing else InstagramError
            raise kind("인스타그램이 응답하지 않습니다. 잠시 후 다시 시도해 주세요.") from None
        if "error" in payload or not response.ok:
            error = payload.get("error", {})
            if not isinstance(error, dict):
                error = {}
            code = error.get("code")
            if code == 190:
                raise InstagramError("인스타그램 연결이 만료되었습니다. 연결을 해제한 뒤 다시 연결해 주세요.")
            if code in (10, 200):
                raise InstagramError("게시 권한이 없습니다. 다시 연결하면서 모든 권한을 허용해 주세요.")
            if code in (4, 9, 17, 32, 613):
                raise InstagramError("인스타그램 게시 한도에 도달했습니다. 잠시 후 다시 시도해 주세요.")
            # Meta's error message can echo request data; expose only safe error identifiers.
            details = ", ".join(f"{key}={error[key]}" for key in ("code", "error_subcode", "type") if error.get(key))
            raise InstagramError(f"인스타그램이 요청을 거절했습니다 (HTTP {response.status_code}{', ' + details if details else ''}).")
        return payload

    def remaining(self):
        result = self.request("GET", f"{self.user_id}/content_publishing_limit", fields="quota_usage,config")
        try:
            quota = result["data"][0]
            return max(0, int(quota["config"]["quota_total"]) - int(quota["quota_usage"]))
        except (KeyError, IndexError, TypeError, ValueError):
            raise InstagramError("인스타그램 게시 한도를 확인하지 못했습니다. 잠시 후 다시 시도해 주세요.") from None

    def wait_ready(self, container_id, video=False):
        limit, interval = (300, 5) if video else (60, 2)
        deadline = time.monotonic() + limit
        while (left := deadline - time.monotonic()) > 0:
            status = self.request("GET", container_id, timeout=min(15, max(0.1, left)), fields="status_code").get("status_code")
            if status == "FINISHED":
                return
            if status in {"ERROR", "EXPIRED"}:
                raise InstagramError("인스타그램이 파일을 처리하지 못했습니다. 다른 파일로 다시 시도해 주세요.")
            time.sleep(min(interval, max(0, deadline - time.monotonic())))
        raise InstagramError(f"인스타그램 처리 시간이 {limit}초를 초과했습니다. 잠시 후 다시 시도해 주세요.")

    def container(self, video, **parameters):
        container_id = self.require_id(self.request("POST", f"{self.user_id}/media", **parameters))
        self.wait_ready(container_id, video)
        return container_id

    def create_container(self, media, caption):
        """media: [(kind, public URL), ...]"""
        if not 1 <= len(media) <= 10:
            raise InstagramError("사진·영상을 1~10개 선택해 주세요.")
        if len(media) == 1:
            kind, url = media[0]
            if kind == "video":
                return self.container(True, media_type="REELS", video_url=url, share_to_feed="true", caption=caption)
            return self.container(False, image_url=url, caption=caption)
        children = [
            self.container(True, media_type="VIDEO", video_url=url, is_carousel_item="true") if kind == "video"
            else self.container(False, image_url=url, is_carousel_item="true")
            for kind, url in media]
        return self.container(any(kind == "video" for kind, _ in media),
                              media_type="CAROUSEL", children=",".join(children), caption=caption)

    @staticmethod
    def require_id(payload):
        value = str(payload.get("id", ""))
        if not value.isdigit():
            raise InstagramError("인스타그램에서 게시물 번호를 받지 못했습니다.")
        return value

    def publish(self, container_id):
        payload = self.request("POST", f"{self.user_id}/media_publish", creation_id=container_id)
        try:
            return self.require_id(payload)
        except InstagramError:
            raise PublishUncertain("게시 결과 번호를 받지 못했습니다.") from None

    def permalink(self, media_id):
        url = self.request("GET", media_id, fields="permalink").get("permalink", "")
        if not re.fullmatch(r"https://(?:www\.)?instagram\.com/[^\s]+", url):
            raise InstagramError("게시는 완료했지만 링크를 조회하지 못했습니다. 인스타그램에서 확인해 주세요.")
        return url

    def recent(self):
        return self.request("GET", f"{self.user_id}/media", fields="caption,permalink,timestamp", limit=10).get("data", [])


def upload_post(client, host, items, caption, progress=lambda message: None):
    """Returns {"status": "성공" | "실패" | "확인 필요", "permalink", "detail"}; never raises."""
    hosted, notes = [], []
    status, link, media_id, publishing = "실패", "", "", False
    try:
        validate_caption(caption)
        if client.remaining() == 0:
            raise InstagramError("오늘 게시할 수 있는 횟수를 모두 사용했습니다. 내일 다시 시도해 주세요.")
        media = []
        for index, item in enumerate(items, 1):
            progress(f"파일 {index}/{len(items)} 전송 중")
            public_id = f"insta-uploader/{uuid.uuid4().hex}"
            hosted.append((item["kind"], public_id))  # Recorded before sending, so a timed-out upload is still cleaned up.
            media.append((item["kind"], host.upload(item, public_id)))
        progress("인스타그램에서 처리 중 (영상은 몇 분 걸릴 수 있습니다)")
        container_id = client.create_container(media, caption)
        progress("게시하는 중")
        publishing = True
        media_id = client.publish(container_id)
        status = "성공"
        link = client.permalink(media_id)
    except PublishUncertain:
        status = "확인 필요"
        notes.append("게시 요청 후 응답이 끊겼습니다. 중복 게시를 막기 위해 인스타그램에서 올라갔는지 먼저 확인해 주세요.")
    except ValueError as error:
        notes.append(str(error))
    except Exception:
        if not media_id:
            status = "확인 필요" if publishing else "실패"
        notes.append("작업을 끝내지 못했습니다. 인스타그램에서 게시 여부를 확인해 주세요." if publishing
                     else "작업을 끝내지 못했습니다. 잠시 후 다시 시도해 주세요.")
    finally:
        for kind, public_id in hosted:
            try:
                host.delete(kind, public_id)
            except Exception:
                # Operator's concern, not the seller's: goes to the server log.
                print(f"Cloudinary cleanup failed, delete manually: {kind} {public_id}", flush=True)
    return {"status": status, "permalink": link, "detail": "\n".join(notes)}
