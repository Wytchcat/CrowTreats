"""ffmpeg's ffbuild/bin2c.c in Python, for a computer with no C compiler of its own: bin2c.py INPUT OUTPUT [NAME]."""
import os
import sys

src, out = sys.argv[1], sys.argv[2]
name = sys.argv[3] if len(sys.argv) > 3 else os.path.basename(src).replace(".", "_")
with open(src, "rb") as f:
    data = f.read()
with open(out, "w", newline="\n") as f:
    f.write("const unsigned char ff_%s_data[] = { %s0x00 };\n" % (name, "".join("0x%02x, " % b for b in data)))
    f.write("const unsigned int ff_%s_len = %d;\n" % (name, len(data)))
