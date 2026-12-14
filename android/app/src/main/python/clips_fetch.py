"""Get a YouTube video with yt-dlp. The only module in the app that uses the network.
No cookies, no logins, one video at a time, subtitles only if the creator uploaded them."""
import glob
import json
import os

import yt_dlp

import clips_android as engine
import clips_core as core

FORMATS = {  # H.264 and AAC first: every phone can play them and they decode fastest
    "1080p": "bv*[height<=1080][vcodec^=avc]+ba[acodec^=mp4a]/bv*[height<=1080]+ba/b[height<=1080]",
    "720p": "bv*[height<=720][vcodec^=avc]+ba[acodec^=mp4a]/bv*[height<=720]+ba/b[height<=720]",
    "best": "bv*+ba/b",
}


def fetch(url, folder, quality, listener):
    """url is the plain link of one video (SharedLink made it). Returns JSON {video, subs, title}."""
    os.makedirs(folder, exist_ok=True)

    def hook(d):
        if engine.CANCEL.is_set():
            raise yt_dlp.utils.DownloadCancelled("Cancelled.")
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            listener.progress(float(done), float(total), "Fetching: %d MB" % (done // 1000000))

    opts = {
        "format": FORMATS[quality], "noplaylist": True, "quiet": True, "noprogress": True, "cachedir": False,
        "outtmpl": os.path.join(folder, "%(title).80B [%(id)s].%(ext)s"),
        "ffmpeg_location": os.environ["CLIPS_FFMPEG_DIR"], "progress_hooks": [hook],
        "writesubtitles": True, "writeautomaticsub": False, "subtitleslangs": ["en.*", "-live_chat"],
        "postprocessors": [{"key": "FFmpegSubtitlesConvertor", "format": "srt", "when": "before_dl"}],
    }
    listener.progress(0.0, 0.0, "Looking up the video")
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except yt_dlp.utils.DownloadCancelled:
        raise core.ClipsError("Cancelled.")
    except yt_dlp.utils.DownloadError as e:
        if "not a bot" in str(e):      # YouTube's robot check; this app never signs in or uses cookies
            raise core.ClipsError("YouTube is asking for a sign-in to check you are not a robot. This app never signs in. "
                                  "Try again later or on another network, or choose a video already on the phone.")
        raise core.ClipsError("YouTube did not give the video: %s" % str(e).replace("ERROR: ", "")[-300:])
    video = info["requested_downloads"][0]["filepath"]
    srt = sorted(glob.glob(glob.escape(os.path.splitext(video)[0]) + "*.srt"))
    return json.dumps({"video": video, "subs": srt[0] if srt else "", "title": info.get("title") or ""})
