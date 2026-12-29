"""TEMPORARY (#577): the README's film and pictures out of the recordings of promo.py.

    pictures.py <out folder> <film folder> <from> <to> <still at> <styles folder> <frame>

The first three times are in s after the key was pressed, <frame> is the number of a
picture. Needs Pillow and the WebP tools (apt package webp), runs on Linux.

Every frame of the film is the part of the picture that changed, coded anew and
opaque: the usual encoders keep blocks that changed only a little, which leaves
dirt in the soft light of the icon."""
import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

FPS = 20
RADIUS = 21  # px, 12 at the scaling of 1.75


def rounded(picture):
    """With round corners, so that it looks right on a light and on a dark page."""
    big = Image.new("L", (picture.width * 4, picture.height * 4), 0)
    ImageDraw.Draw(big).rounded_rectangle((0, 0, big.width - 1, big.height - 1), RADIUS * 4, fill=255)
    picture = picture.convert("RGBA")
    picture.putalpha(big.resize(picture.size, Image.LANCZOS))
    return picture


def coded(picture, quality, out, tmp):
    source = Path(tmp) / (Path(out).stem + ".png")
    picture.save(source, compress_level=1)
    subprocess.run(["cwebp", "-quiet", "-q", str(quality), "-m", "6", "-sharp_yuv", "-alpha_q", "100",
                    str(source), "-o", str(out)], check=True)


class Recording:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.times = json.loads((self.folder / "times.json").read_text())
        events = self.folder / "events.json"
        self.zero = next(at for at, name in json.loads(events.read_text()) if name == "key") if events.exists() else 0

    def number(self, second):
        return min(self.times, key=lambda t: abs(t[0] - self.zero - second))[1]

    def picture(self, number):
        return Image.open(self.folder / f"{number:04}.png").convert("RGB")


def film(recording, begin, end, out, tmp, quality=72):
    order = [recording.number(begin + i / FPS) for i in range(round((end - begin) * FPS))]
    pictures = {n: recording.picture(n) for n in set(order)}
    first = pictures[order[0]]
    plan = [[(0, 0), rounded(first), 1000 / FPS]]
    for a, b in zip(order, order[1:]):
        box = None if a == b else ImageChops.difference(pictures[a], pictures[b]).getbbox()
        if box is None:
            plan[-1][2] += 1000 / FPS
            continue
        x, y = box[0] // 2 * 2, box[1] // 2 * 2  # the format takes even places only
        assert y >= RADIUS and box[3] <= first.height - RADIUS, "a corner changed"
        plan.append([(x, y), pictures[b].crop((x, y, *box[2:])), 1000 / FPS])
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda job: coded(job[1][1], 90 if job[0] == 0 else quality, f"{tmp}/{job[0]}.webp", tmp), enumerate(plan)))
    command = ["webpmux"]
    for i, ((x, y), _, ms) in enumerate(plan):
        command += ["-frame", f"{tmp}/{i}.webp", f"+{round(ms)}+{x}+{y}+0-b"]
    subprocess.run([*command, "-loop", "0", "-bgcolor", "0,0,0,0", "-o", str(out)], check=True, stderr=subprocess.DEVNULL)


def main(out, film_folder, begin, end, still, styles_folder, frame):
    out, take, styles = Path(out), Recording(film_folder), Recording(styles_folder)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        film(take, float(begin), float(end), out / "dictation.webp", tmp)
        coded(rounded(take.picture(take.number(float(still)))), 90, out / "dictation-still.webp", tmp)
        coded(rounded(styles.picture(int(frame))), 90, out / "icon-styles.webp", tmp)
    for path in sorted(out.glob("*.webp")):
        with Image.open(path) as picture:
            print(path.name, picture.size, getattr(picture, "n_frames", 1), "frames", path.stat().st_size, "bytes")


main(*sys.argv[1:])
