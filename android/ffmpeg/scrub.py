"""ffmpeg writes its build folders into its own programs. They name the person who built it, so every
"C:/Users/<name>" (or "/c/Users/<name>") is overwritten with "/build" padded to the same length, which leaves the file's layout unchanged."""
import re
import sys

# both spellings: C:/Users/<name> and the Git Bash /c/Users/<name>
HOME = re.compile(rb"(?:[A-Za-z]:|/[A-Za-z])[/\\]+Users[/\\]+[^/\\\x00'\"]+")


def scrub(data):
    return HOME.sub(lambda m: b"/build".ljust(len(m.group(0)), b"/")[:len(m.group(0))], data)


if __name__ == "__main__":
    for path in sys.argv[1:]:
        with open(path, "rb") as f:
            data = f.read()
        with open(path, "wb") as f:
            f.write(scrub(data))
        print("%s: %d folder names removed" % (path, len(HOME.findall(data))))
