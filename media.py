"""Photo/video preparation, frames for the AI, and temporary Cloudinary hosting."""
import hashlib
import math
import re
import subprocess
import tempfile
import time
from io import BytesIO
from pathlib import Path

import imageio_ffmpeg
import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError

IMAGE_TYPES = ("jpg", "jpeg", "png")
VIDEO_TYPES = ("mp4", "mov")
MIN_SECONDS = 3  # Instagram's minimum
# ponytail: 3 min at 4 Mbps stays under Cloudinary's 100 MB free limit; Instagram itself allows 15 min.
MAX_SECONDS = 180
MIN_CUT_SECONDS = 2
REEL_SIZE = (1080, 1920)
FONT = Path(__file__).parent / "assets" / "NanumSquareRoundB.ttf"
H264 = ("-c:v", "libx264", "-preset", "veryfast", "-crf", 23, "-maxrate", "4M", "-bufsize", "8M", "-g", 60, "-flags", "+cgop")
AAC = ("-c:a", "aac", "-b:a", "128k", "-ar", 48000, "-ac", 2)


def prepare_image(data, ratio=None):
    try:
        with Image.open(BytesIO(data)) as source:
            if source.format not in {"JPEG", "PNG"}:
                raise ValueError("실제 파일 형식이 JPG 또는 PNG가 아닙니다.")
            source = ImageOps.exif_transpose(source)
            source.thumbnail((1440, 1440), Image.Resampling.LANCZOS)
            rgba = source.convert("RGBA")
            picture = Image.new("RGB", rgba.size, "white")
            picture.paste(rgba, mask=rgba.getchannel("A"))
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError):
        raise ValueError("사진을 읽을 수 없습니다. 파일이 손상되었거나 너무 큰지 확인해 주세요.") from None
    width, height = picture.size
    target = ratio if ratio is not None else max(0.8, min(1.91, width / height))
    if not 0.8 <= target <= 1.91:
        raise ValueError("사진 비율은 4:5부터 1.91:1 사이여야 합니다.")
    # Determine the bounded canvas first, so extreme panoramas cannot allocate huge padding.
    if target >= 1:
        canvas_width = min(1440, max(width, math.ceil(height * target)))
        canvas_height = math.ceil(canvas_width / target)
    else:
        canvas_height = min(1440, max(height, math.ceil(width / target)))
        canvas_width = math.ceil(canvas_height * target)
    canvas_width = max(canvas_width, math.ceil(canvas_height * 0.8))
    canvas_height = max(canvas_height, math.ceil(canvas_width / 1.91))
    picture.thumbnail((canvas_width, canvas_height), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (canvas_width, canvas_height), "white")
    canvas.paste(picture, ((canvas_width - picture.width) // 2, (canvas_height - picture.height) // 2))
    for quality in (92, 85, 75, 65):
        buffer = BytesIO()
        canvas.save(buffer, "JPEG", quality=quality, optimize=True)
        if buffer.tell() <= 8_000_000:
            return buffer.getvalue()
    raise ValueError("사진을 8MB 이하로 줄이지 못했습니다. 다른 사진을 선택해 주세요.")


def ffmpeg(*arguments):
    try:
        return subprocess.run(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-nostdin", "-y", *map(str, arguments)],
            capture_output=True, text=True, errors="replace", timeout=600)
    except subprocess.TimeoutExpired:
        raise ValueError("영상 변환이 너무 오래 걸립니다. 더 짧은 영상을 선택해 주세요.") from None


def open_video(path):
    """Return (safe ffmpeg input arguments, duration in seconds)."""
    # Uploads are untrusted: pinning the demuxer stops a renamed playlist from reading server files or URLs.
    safe_input = ("-protocol_whitelist", "file", "-f", "mov", "-i", path)
    found = re.search(r"Duration: (\d+):(\d+):([\d.]+)", ffmpeg(*safe_input).stderr)
    if not found:
        raise ValueError("영상을 읽을 수 없습니다. MP4 또는 MOV 파일인지 확인해 주세요.")
    return safe_input, int(found[1]) * 3600 + int(found[2]) * 60 + float(found[3])


def encode(output, *arguments):
    if ffmpeg(*arguments, "-map_metadata", -1, "-movflags", "+faststart", output).returncode or not output.exists():
        raise ValueError("영상을 변환하지 못했습니다. 파일이 손상되지 않았는지 확인해 주세요.")


def extract_frames(video, seconds, count):
    ffmpeg("-i", video, "-vf", f"fps={count / seconds:.6f},scale=768:768:force_original_aspect_ratio=decrease",
           "-frames:v", count, "-q:v", 4, video.parent / "frame%02d.jpg")
    frames = [path.read_bytes() for path in sorted(video.parent.glob("frame*.jpg"))]
    if not frames:
        raise ValueError("영상에서 장면을 읽지 못했습니다. 다른 영상을 선택해 주세요.")
    return frames


def prepare_video(data, square=False, frame_count=6):
    """Return (Instagram-ready MP4, JPEG frames in time order)."""
    with tempfile.TemporaryDirectory() as directory:
        source, output = Path(directory) / "source", Path(directory) / "output.mp4"
        source.write_bytes(data)
        safe_input, seconds = open_video(source)
        if not MIN_SECONDS <= seconds <= MAX_SECONDS:
            raise ValueError(f"영상은 {MIN_SECONDS}초 이상 {MAX_SECONDS // 60}분 이하여야 합니다.")
        size = "1080:1080" if square else "'min(1080,iw)':'min(1920,ih)'"
        filters = f"scale={size}:force_original_aspect_ratio=decrease:force_divisible_by=2"
        if square:
            filters += ",pad=1080:1080:(ow-iw)/2:(oh-ih)/2:white"
        encode(output, *safe_input, "-map", "0:v:0", "-map", "0:a:0?",
               "-vf", filters + ",setsar=1,fps=30,format=yuv420p", *H264, *AAC)
        return output.read_bytes(), extract_frames(output, seconds, frame_count)


def subtitle_image(text):
    """Transparent full-frame PNG. Drawn with Pillow, so user text never reaches ffmpeg's filter syntax."""
    text = " ".join(re.sub(r"[^\u0020-\u007e\u00a1-\u00ff\u2010-\u203b\u3131-\u318e\uac00-\ud7a3]", " ", text).split())
    font = ImageFont.truetype(FONT, 72)
    lines, line = [], ""
    for word in text.split():
        joined = f"{line} {word}".strip()
        if line and font.getlength(joined) > 900:
            lines.append(line)
            joined = word
        while font.getlength(joined) > 900:  # A single word wider than the line.
            cut = next(i for i in range(len(joined) - 1, 0, -1) if font.getlength(joined[:i]) <= 900)
            lines.append(joined[:cut])
            joined = joined[cut:]
        line = joined
    canvas, buffer = Image.new("RGBA", REEL_SIZE), BytesIO()
    # Centered at 68% height, above the area Instagram covers with the account name and caption.
    ImageDraw.Draw(canvas).multiline_text((540, 1300), "\n".join([*lines, line]), font=font, fill="white", anchor="mm",
                                          align="center", spacing=18, stroke_width=6, stroke_fill="black")
    canvas.save(buffer, "PNG")
    return buffer.getvalue()


def assemble_reel(cuts):
    """cuts: [(video bytes, subtitle, seconds), ...]. Original sound is dropped; music is added in Instagram."""
    with tempfile.TemporaryDirectory() as directory:
        directory = Path(directory)
        source, overlay, output = directory / "source", directory / "subtitle.png", directory / "reel.mp4"
        names, total = [], 0
        for number, (data, subtitle, seconds) in enumerate(cuts, 1):
            try:
                source.write_bytes(data)
                overlay.write_bytes(subtitle_image(subtitle))
                safe_input, duration = open_video(source)
                if duration < MIN_CUT_SECONDS:
                    raise ValueError(f"{MIN_CUT_SECONDS}초보다 짧습니다. 5초 정도로 다시 찍어 주세요.")
                used = min(seconds, duration)
                segment = directory / f"cut{number}.mp4"
                # The middle part skips the shake of pressing the record button.
                encode(segment, "-ss", f"{(duration - used) / 2:.3f}", *safe_input, "-i", overlay, "-filter_complex",
                       "[0:v:0]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30[v];"
                       "[v][1:v]overlay,format=yuv420p[out]", "-map", "[out]", "-t", f"{used:.3f}", *H264)
            except ValueError as error:
                raise ValueError(f"{number}번째 컷: {error}") from None
            names.append(f"file '{segment.name}'\n")
            total += used
        (directory / "list.txt").write_text("".join(names))
        encode(output, "-f", "concat", "-i", directory / "list.txt", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
               "-map", "0:v", "-map", "1:a", "-c:v", "copy", *AAC, "-t", f"{total:.3f}")
        return {"kind": "video", "data": output.read_bytes(), "frames": extract_frames(output, total, 6)}


def prepare(name, data, carousel):
    """Carousels share one square canvas because Instagram crops later slides to the first one."""
    if name.lower().rsplit(".", 1)[-1] in VIDEO_TYPES:
        video, frames = prepare_video(data, square=carousel, frame_count=2 if carousel else 6)
        return {"kind": "video", "data": video, "frames": frames}
    jpeg = prepare_image(data, ratio=1 if carousel else None)
    return {"kind": "image", "data": jpeg, "frames": [jpeg]}


class Cloudinary:
    def __init__(self, cloud_name, api_key, api_secret):
        self.base = f"https://api.cloudinary.com/v1_1/{cloud_name}"
        self.api_key, self.api_secret = api_key, api_secret

    def request(self, kind, action, parameters, files=None):
        parameters = {**parameters, "timestamp": str(int(time.time()))}
        signature = "&".join(f"{key}={parameters[key]}" for key in sorted(parameters))
        data = {**parameters, "api_key": self.api_key,
                "signature": hashlib.sha1((signature + self.api_secret).encode()).hexdigest()}
        try:
            response = requests.post(f"{self.base}/{kind}/{action}", data=data, files=files, timeout=(10, 300))
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError):
            raise ValueError("파일을 임시 저장소에 올리지 못했습니다. 잠시 후 다시 시도해 주세요.") from None

    def upload(self, item, public_id):
        file = ("media.mp4", item["data"], "video/mp4") if item["kind"] == "video" else ("media.jpg", item["data"], "image/jpeg")
        url = self.request(item["kind"], "upload", {"public_id": public_id}, {"file": file}).get("secure_url", "")
        if not url.startswith("https://"):
            raise ValueError("임시 저장소 주소를 받지 못했습니다. 잠시 후 다시 시도해 주세요.")
        return url

    def delete(self, kind, public_id):
        result = self.request(kind, "destroy", {"public_id": public_id, "invalidate": "true"})
        if result.get("result") not in {"ok", "not found"}:
            raise ValueError("임시 파일을 삭제하지 못했습니다.")
