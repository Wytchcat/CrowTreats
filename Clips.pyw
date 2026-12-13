"""Double-click to open the clips window, with no console. Finds an ffmpeg unpacked under Documents if none is set."""
import glob
import os

import clips_window

if not os.environ.get("CLIPS_FFMPEG_DIR"):
    found = sorted(glob.glob(os.path.expanduser(os.path.join("~", "Documents", "ffmpeg*", "*", "bin"))))
    if found:
        os.environ["CLIPS_FFMPEG_DIR"] = found[-1]
clips_window.main()
