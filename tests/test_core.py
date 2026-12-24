"""Offline checks: python -m unittest discover -s tests -v"""
import json
import subprocess
import tempfile
import time
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
import imageio_ffmpeg
import requests
from PIL import Image
from streamlit.testing.v1 import AppTest

import ai
import instagram
import media

APP = str(Path(__file__).parent.parent / "app.py")
PHOTO = {"kind": "image", "data": b"jpeg", "frames": [b"jpeg"]}
VIDEO = {"kind": "video", "data": b"mp4", "frames": [b"one", b"two"]}


def png(size=(400, 400), color=(255, 0, 0, 255), **options):
    buffer = BytesIO()
    Image.new("RGBA", size, color).save(buffer, "PNG", **options)
    return buffer.getvalue()


def clip(seconds=4, size="640x360", audio=True):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "clip.mov"
        sound = ["-f", "lavfi", "-i", "sine"] if audio else []
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-f", "lavfi", "-i", f"testsrc=size={size}:rate=24",
                        *sound, "-t", str(seconds), "-pix_fmt", "yuv420p", str(path)], check=True, capture_output=True)
        return path.read_bytes()


def describe(video):
    with tempfile.NamedTemporaryFile(suffix=".mp4") as file:
        file.write(video)
        file.flush()
        return media.ffmpeg("-i", file.name).stderr


class MediaTests(unittest.TestCase):
    def test_image_padding_transparency_and_limits(self):
        for size in ((400, 1200), (2400, 400), (1441, 1800), (400, 400), (1, 30), (30, 1)):
            data = media.prepare_image(png(size, (255, 0, 0, 0)))
            with Image.open(BytesIO(data)) as result:
                self.assertEqual((result.format, result.mode), ("JPEG", "RGB"))
                self.assertLessEqual(max(result.size), 1440)
                self.assertTrue(0.8 <= result.width / result.height <= 1.91)
                self.assertEqual(result.getpixel((0, 0)), (255, 255, 255))

    def test_exif_rotation(self):
        exif, buffer = Image.Exif(), BytesIO()
        exif[274] = 6
        Image.new("RGB", (100, 60), "red").save(buffer, "JPEG", exif=exif)
        with Image.open(BytesIO(media.prepare_image(buffer.getvalue()))) as result:
            self.assertGreater(result.height, result.width)

    def test_invalid_files(self):
        gif = BytesIO()
        Image.new("RGB", (2, 2)).save(gif, "GIF")
        for data in (b"not an image", gif.getvalue()):
            with self.assertRaises(ValueError):
                media.prepare_image(data)
        with self.assertRaises(ValueError):
            media.prepare_video(b"not a video")

    def test_video_becomes_instagram_ready_with_frames(self):
        single = media.prepare("상품.MOV", clip(size="2560x1440"), carousel=False)
        self.assertEqual((single["kind"], len(single["frames"])), ("video", 6))
        info = describe(single["data"])
        for expected in ("h264", "yuv420p", "1080x608", "30 fps", "aac"):
            self.assertIn(expected, info)
        self.assertLess(single["data"].index(b"moov"), single["data"].index(b"mdat"))
        self.assertEqual(Image.open(BytesIO(single["frames"][0])).format, "JPEG")
        square = media.prepare("a.mp4", clip(size="360x640", audio=False), carousel=True)
        self.assertIn("1080x1080", describe(square["data"]))
        self.assertEqual(len(square["frames"]), 2)

    def test_video_length_and_disguised_playlist_rejected(self):
        with self.assertRaisesRegex(ValueError, "3초"):
            media.prepare_video(clip(seconds=1))
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "private.mov"
            target.write_bytes(clip())
            for playlist in (f"#EXTM3U\n#EXTINF:4,\n{target}\n#EXT-X-ENDLIST\n", f"ffconcat version 1.0\nfile '{target}'\n"):
                with self.assertRaisesRegex(ValueError, "읽을 수 없습니다"):
                    media.prepare_video(playlist.encode())


class ReelTests(unittest.TestCase):
    def test_five_cuts_become_one_vertical_reel_with_subtitles(self):
        wide, tall = clip(seconds=6, size="640x360"), clip(seconds=3, size="360x640", audio=False)
        cuts = [(tall, "첫인상", 3), (wide, "", 4), (tall, "도톰한 원단: 100% '면'", 4), (wide, "주머니", 4), (tall, "마무리", 3)]
        reel = media.assemble_reel(cuts)
        info = describe(reel["data"])
        for expected in ("h264", "yuv420p", "1080x1920", "30 fps", "aac"):
            self.assertIn(expected, info)
        # The third cut is only 3 seconds long, so 3+4+3+4+3.
        self.assertRegex(info, r"Duration: 00:00:1[67]\.")
        self.assertEqual((reel["kind"], len(reel["frames"])), ("video", 6))

    def test_too_short_or_unreadable_cut_names_the_cut(self):
        good = clip(seconds=3)
        for bad, message in ((clip(seconds=1), "2번째 컷.*2초"), (b"not a video", "2번째 컷.*읽을 수 없")):
            with self.assertRaisesRegex(ValueError, message):
                media.assemble_reel([(good, "", 3), (bad, "", 3)])

    def test_subtitle_wraps_inside_the_frame_and_drops_unsupported_emoji(self):
        with Image.open(BytesIO(media.subtitle_image("가" * 30))) as image:
            left, top, right, bottom = image.getchannel("A").getbbox()
            self.assertEqual(image.size, (1080, 1920))
            self.assertTrue(left >= 60 and right <= 1020 and top > 960 and bottom < 1560, (left, top, right, bottom))
        self.assertEqual(media.subtitle_image("원단 😀✨"), media.subtitle_image("원단"))


class CaptionTests(unittest.TestCase):
    def test_limits_and_tags(self):
        ai.validate_caption("가" * 2200)
        tags = " ".join(f"#태그{i}" for i in range(30))
        ai.validate_caption(ai.assemble_caption("본문", tags))
        for bad in ("가" * 2201, "   ", ai.assemble_caption("본문 #추가", tags)):
            with self.assertRaises(ValueError):
                ai.validate_caption(bad)
        self.assertEqual(ai.assemble_caption("  내용  ", "태그 #태그, #Brand #other #brand"), "내용\n\n#태그 #Brand #other")
        with self.assertRaises(ValueError):
            ai.parse_hashtags("#잘못된-태그")
        self.assertEqual(ai.clean_hashtags(["#t-shirt", "#캠핑 용품", "#", "tshirt"]), ["#tshirt", "#캠핑용품"])

    def test_generation_sends_every_frame_and_merges_fixed_tags(self):
        answer = {"caption": "상품 소개", "hashtags": [f"#태-그{i}" for i in range(25)]}
        message = SimpleNamespace(refusal=None, content=json.dumps(answer))
        with patch("ai.OpenAI") as factory:
            create = factory.return_value.__enter__.return_value.chat.completions.create
            create.return_value = SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")])
            result = ai.generate([PHOTO, VIDEO], {"제품명": "", "말투": "친근", "fixed_hashtags": " ".join(f"브랜드{i}" for i in range(10))}, "key", "model")
            content = create.call_args.kwargs["messages"][1]["content"]
        self.assertEqual((len(result["hashtags"]), result["hashtags"][0], result["hashtags"][10]), (30, "#브랜드0", "#태그0"))
        self.assertEqual(sum(part["type"] == "image_url" for part in content), 3)
        self.assertNotIn("제품명", content[0]["text"])
        with self.assertRaises(ValueError):
            ai.generate([], {}, "key", "model")

    def test_cut_plan_has_five_cards_with_fixed_roles_and_short_subtitles(self):
        answer = {f"cut{i}": {"instruction": f" 지시 {i} ", "subtitle": "자" * 40} for i in range(1, 6)}
        message = SimpleNamespace(refusal=None, content=json.dumps(answer))
        with patch("ai.OpenAI") as factory:
            create = factory.return_value.__enter__.return_value.chat.completions.create
            create.return_value = SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")])
            cuts = ai.plan_cuts(PHOTO, {"자랑 한마디": "안 구겨져요", "가격": ""}, False, "key", "model")
            system, user = create.call_args.kwargs["messages"]
        self.assertEqual([cut["title"] for cut in cuts], ["첫인상", "전체 모습", "원단", "자랑할 곳", "마무리"])
        self.assertEqual(sum(cut["seconds"] for cut in cuts), 18)
        self.assertEqual(cuts[0]["instruction"], "지시 1")
        self.assertTrue(all(len(cut["subtitle"]) == 30 for cut in cuts))
        self.assertIn("안 구겨져요", user["content"][0]["text"])
        self.assertIn("옷걸이", user["content"][0]["text"])
        self.assertEqual(user["content"][-1]["type"], "image_url")

    def test_timeout_retries_three_times(self):
        error = ai.APITimeoutError(request=httpx.Request("POST", "https://example.com"))
        with patch("ai.OpenAI") as factory, patch("ai.time.sleep") as sleep:
            create = factory.return_value.__enter__.return_value.chat.completions.create
            create.side_effect = error
            with self.assertRaises(ValueError):
                ai.generate([PHOTO], {}, "key", "model")
            self.assertEqual(create.call_count, 4)
            self.assertEqual([call.args[0] for call in sleep.call_args_list], [1, 2, 4])


class InstagramTests(unittest.TestCase):
    def test_token_alone_identifies_the_account(self):
        for payload in ({"user_id": "123", "username": "shop"}, {"data": [{"user_id": 123, "username": "shop"}]}):
            with patch("instagram.requests.request") as request:
                request.return_value.json.return_value = payload
                client = instagram.connect("  my-token\n")
                self.assertEqual((client.user_id, client.token, client.username), ("123", "my-token", "shop"))
                self.assertNotIn("my-token", request.call_args.args[1] + str(request.call_args.kwargs["params"]))

    def test_bad_tokens_are_explained_without_exposing_them(self):
        with patch("instagram.requests.request") as request:
            for token in ("", "   ", "토큰", "two words"):
                with self.assertRaisesRegex(instagram.InstagramError, "토큰"):
                    instagram.connect(token)
            request.assert_not_called()
            request.return_value.json.return_value = {"error": {"code": 190, "message": "bad secret-token"}}
            with self.assertRaisesRegex(instagram.InstagramError, "토큰이 만료") as caught:
                instagram.connect("secret-token")
            self.assertNotIn("secret-token", str(caught.exception))
            request.return_value.json.return_value = {"username": "shop"}
            with self.assertRaises(instagram.InstagramError):
                instagram.connect("secret-token")

    def test_videos_are_sent_directly_to_instagram(self):
        client = instagram.Instagram("123", "token")
        def run(items):
            ids = iter(["11", "12", "13"])
            with patch.object(client, "request", side_effect=lambda *a, **k: {"id": next(ids)}) as request, \
                    patch.object(client, "wait_ready"), patch("instagram.requests.post") as post:
                post.return_value.json.return_value = {"success": True}
                client.create_container(items, "글")
                return [call.kwargs for call in request.call_args_list], post.call_args_list
        created, sent = run([VIDEO])
        self.assertEqual(created, [{"upload_type": "resumable", "media_type": "REELS", "share_to_feed": "true", "caption": "글"}])
        self.assertEqual(sent[0].args[0], "https://rupload.facebook.com/ig-api-upload/v27.0/11")
        self.assertEqual(sent[0].kwargs["data"], b"mp4")
        self.assertEqual(sent[0].kwargs["headers"], {"Authorization": "OAuth token", "offset": "0", "file_size": "3"})
        created, sent = run([VIDEO, VIDEO])
        self.assertEqual(created, [
            {"upload_type": "resumable", "media_type": "VIDEO", "is_carousel_item": "true"},
            {"upload_type": "resumable", "media_type": "VIDEO", "is_carousel_item": "true"},
            {"media_type": "CAROUSEL", "children": "11,12", "caption": "글"}])
        self.assertEqual(len(sent), 2)
        with self.assertRaisesRegex(instagram.InstagramError, "사진"):
            run([VIDEO, PHOTO])

    def test_refused_transfer_stops_without_exposing_token(self):
        client = instagram.Instagram("123", "secret-token")
        for behavior in ({"side_effect": requests.Timeout("secret-token")}, {"return_value": Mock(ok=False)},
                         {"return_value": Mock(ok=True, json=lambda: {"debug_info": {"message": "secret-token"}})}):
            with patch("instagram.requests.post", **behavior), self.assertRaises(instagram.InstagramError) as caught:
                client.send_video("11", b"mp4")
            self.assertNotIn("secret-token", str(caught.exception))

    def test_wait_limits_and_errors(self):
        client = instagram.Instagram("123", "token")
        with patch.object(client, "request", return_value={"status_code": "ERROR"}), self.assertRaises(instagram.InstagramError):
            client.wait_ready("1")
        with patch("instagram.time.monotonic", side_effect=[0, 301]), self.assertRaisesRegex(instagram.InstagramError, "300초"):
            client.wait_ready("1")

    def test_api_errors_do_not_expose_token(self):
        client = instagram.Instagram("123", "secret-token")
        response = Mock(status_code=403, ok=False)
        response.json.return_value = {"error": {"message": "echo secret-token", "code": 999}}
        with patch("instagram.requests.request", return_value=response), self.assertRaises(instagram.InstagramError) as caught:
            client.remaining()
        self.assertIn("code=999", str(caught.exception))
        self.assertNotIn("secret-token", str(caught.exception))

    def test_lost_publish_response_is_uncertain_and_not_retried(self):
        client = instagram.Instagram("123", "token")
        for behavior in ({"side_effect": requests.Timeout()}, {"return_value": Mock(status_code=503)}):
            with patch("instagram.requests.request", **behavior) as request:
                with self.assertRaises(instagram.PublishUncertain):
                    client.publish("1")
                self.assertEqual(request.call_count, 1)

    def test_upload_outcomes(self):
        lost, failed = instagram.PublishUncertain("x"), instagram.InstagramError("x")
        for where, error, expected in (
                (None, None, "성공"), ("permalink", failed, "성공"), ("permalink", RuntimeError(), "성공"),
                ("publish", lost, "확인 필요"), ("publish", RuntimeError(), "확인 필요"), ("publish", failed, "실패"),
                ("create_container", failed, "실패"), ("create_container", RuntimeError(), "실패")):
            with self.subTest(where=where, error=error):
                client = Mock()
                client.permalink.return_value = "https://www.instagram.com/p/a/"
                if where:
                    getattr(client, where).side_effect = error
                self.assertEqual(instagram.upload_post(client, [VIDEO], "글")["status"], expected)
                self.assertEqual(client.publish.call_count, 0 if where == "create_container" else 1)


class AppTests(unittest.TestCase):
    def app(self, **secrets):
        app = AppTest.from_file(APP, default_timeout=20)
        app.secrets["openai_api_key"] = "value"
        for key, value in secrets.items():
            app.secrets[key] = value
        return app

    def click(self, app, label):
        next(button for button in app.button if label in button.label).click()
        return app.run()

    def labels(self, app):
        return [button.label for button in app.button]

    def test_only_the_ai_key_is_required(self):
        app = self.app(openai_api_key="").run()
        self.assertIn("openai_api_key", app.error[0].value)
        app = self.app().run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.file_uploader), 1)

    def test_access_code_guards_the_app_when_set(self):
        app = self.app(access_code="비밀1").run()
        self.assertEqual(len(app.file_uploader), 0)
        app.text_input[0].set_value("wrong")
        self.click(app, "들어가기")
        self.assertEqual((len(app.error), len(app.file_uploader)), (1, 0))
        app.text_input[0].set_value("비밀1")
        self.click(app, "들어가기")
        self.assertEqual(len(app.file_uploader), 1)

    def test_login_generate_and_publish_once(self):
        app = self.app()
        client = instagram.Instagram("1", "token", "shop")
        with patch("instagram.connect", return_value=client) as connect, \
                patch("ai.generate", return_value={"caption": "멋진 상품", "hashtags": ["#상품"]}) as generate, \
                patch("media.prepare", return_value={**VIDEO, "data": clip(3)}), \
                patch("instagram.upload_post") as upload:
            def slow(*_):
                time.sleep(1)
                return {"status": "성공", "permalink": "https://www.instagram.com/p/a/", "detail": ""}
            upload.side_effect = slow
            app.run()
            self.assertFalse(any("토큰" in field.label for field in app.text_input))
            app.radio(key="mode").set_value("사진·영상 올리기").run()
            app.file_uploader[0].set_value([("a.mp4", b"a", "video/mp4"), ("b.mov", b"b", "video/quicktime")])
            app.run()
            self.click(app, "자동 생성")
            self.assertFalse(app.exception)
            self.assertEqual(app.text_area(key="caption").value, "멋진 상품")
            self.assertEqual(len(generate.call_args.args[0]), 2)

            # Only now, with the result on screen, is the token requested; a bad one loses no work.
            self.assertFalse(any("게시하기" in label for label in self.labels(app)))
            connect.side_effect = instagram.InstagramError("토큰이 만료되었습니다.")
            app.text_input(key="token").set_value("bad")
            self.click(app, "연결하기")
            self.assertIn("토큰", app.error[0].value)
            connect.side_effect = None
            app.text_input(key="token").set_value("my-token")
            self.click(app, "연결하기")
            connect.assert_called_with("my-token")
            upload.assert_not_called()
            self.assertEqual(app.text_area(key="caption").value, "멋진 상품")
            self.click(app, "다른 계정")
            self.assertEqual(app.text_area(key="caption").value, "멋진 상품")
            app.text_input(key="token").set_value("my-token")
            self.click(app, "연결하기")
            self.click(app, "게시하기")
            self.assertTrue(app.text_area(key="caption").disabled)
            self.assertFalse(any("게시하기" in button.label for button in app.button))
            time.sleep(1.2)
            app.run()
            self.assertFalse(app.exception)
            self.assertIn("게시했습니다", app.success[0].value)
            self.assertFalse(any("게시하기" in button.label for button in app.button))
            self.assertEqual(upload.call_count, 1)
            self.assertEqual(upload.call_args.args[2], "멋진 상품\n\n#상품")
            self.click(app, "새 게시물")
            self.assertEqual(app.text_area(key="caption").value, "")

    def test_guided_reel_from_cards_to_caption(self):
        plan = [{"title": f"컷{i}", "seconds": 4, "instruction": "천천히 돌아 주세요", "subtitle": f"자막{i}"} for i in range(5)]
        app = self.app()
        with patch("ai.plan_cuts", return_value=plan) as planner, \
                patch("media.assemble_reel", return_value={**VIDEO, "data": clip(3)}) as assemble, \
                patch("ai.generate", return_value={"caption": "릴스 글", "hashtags": ["#셔츠"]}) as generate:
            app.run()
            self.assertEqual(app.radio(key="mode").value, "컷 따라 릴스 만들기")
            app.file_uploader[0].set_value(("shirt.png", png(), "image/png")).run()
            app.text_input(key="brag0").set_value("안 구겨져요").run()
            self.click(app, "컷 카드 만들기")
            self.assertEqual(planner.call_args.args[1]["자랑 한마디"], "안 구겨져요")
            self.assertEqual(len(app.file_uploader), 6)
            self.assertTrue(next(b for b in app.button if b.label == "릴스 만들기").disabled)

            for index in range(1, 6):
                app.file_uploader[index].set_value((f"{index}.mov", f"clip{index}".encode(), "video/quicktime"))
            app.text_input(key="subtitle1-2").set_value("고친 자막")
            app.run()
            self.click(app, "릴스 만들기")
            self.assertFalse(app.exception)
            cuts = assemble.call_args.args[0]
            self.assertEqual([cut[0] for cut in cuts], [f"clip{i}".encode() for i in range(1, 6)])
            self.assertEqual(cuts[2][1:], ("고친 자막", 4))

            self.assertEqual(app.get("download_button")[0].proto.label, "영상 저장하기")
            self.click(app, "자동 생성")
            self.assertEqual(app.text_area(key="caption").value, "릴스 글")
            self.assertEqual(generate.call_args.args[1]["자랑 한마디"], "안 구겨져요")
            self.assertEqual(assemble.call_count, 1)

            # An edited subtitle makes the finished reel stale, so it can no longer be used.
            app.text_input(key="subtitle1-0").set_value("새 자막").run()
            self.assertTrue(next(b for b in app.button if b.label == "다시 생성").disabled)

    def test_photos_get_a_caption_but_no_token_request(self):
        app = self.app().run()
        app.radio(key="mode").set_value("사진·영상 올리기").run()
        app.file_uploader[0].set_value([("a.png", png(), "image/png")])
        app.run()
        self.assertFalse(next(b for b in app.button if "자동 생성" in b.label).disabled)
        self.assertTrue(any("사진은" in info.value for info in app.info))
        self.assertFalse(any("토큰" in field.label for field in app.text_input))


if __name__ == "__main__":
    unittest.main()
