import json, os, random, sys, textwrap
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

SRC = SRC = "5e-database/src/2024/en/5e-SRD-Monsters.json"
FONTS = ["DejaVuSans.ttf", "DejaVuSerif.ttf", "LiberationSerif-Regular.ttf", "LiberationSans-Regular.ttf"]
KEYS = ["strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma"]

def font(name, size):
    #fall back to the default font if missing
    try:
        return ImageFont.truetype(name, size)
    except OSError:
        return ImageFont.load_default(size)

def ac_of(m):
    #armor_class is a list or a plain number
    a = m["armor_class"]
    return a[0]["value"] if isinstance(a, list) else a

def text_lines(m):
    names = ["STR", "DEX", "CON", "INT", "WIS", "CHA"]
    cells = [f"{n} {m[k]} ({(m[k] - 10) // 2:+d})" for n, k in zip(names, KEYS)]
    speed = ", ".join(f"{k} {v}" for k, v in m["speed"].items())
    lines = [m["name"], f"{m['size']} {m['type']}, {m['alignment']}",
             f"Armor Class {ac_of(m)}", f"Hit Points {m['hit_points']} ({m['hit_dice']})",
             f"Speed {speed}"]
    #abilities in one or two rows
    if random.random() < 0.5:
        lines.append("   ".join(cells))
    else:
        lines += ["   ".join(cells[:3]), "   ".join(cells[3:])]
    lines += [f"Languages {m['languages'] or '-'}", f"Challenge {m['challenge_rating']} ({m['xp']} XP)"]
    #traits and actions as filler text
    for a in m.get("special_abilities", []):
        lines += textwrap.wrap(f"{a['name']}. {a['desc']}", 80)
    lines.append("Actions")
    for a in m.get("actions", []):
        lines += textwrap.wrap(f"{a['name']}. {a['desc']}", 80)
    return lines

def render(m):
    w, h = 900, 800
    base = random.randint(215, 255)
    bg = (base, base - random.randint(0, 20), base - random.randint(10, 45))
    img = Image.new("RGB", (w, h), bg)
    d = ImageDraw.Draw(img)
    name, size = random.choice(FONTS), random.randint(14, 17)
    f, big = font(name, size), font(name, size + 10)
    x, y = random.randint(20, 60), random.randint(20, 50)
    lines = text_lines(m)
    boxes = []
    #name line
    d.text((x, y), lines[0], font=big, fill=(110, 20, 20))
    boxes.append((lines[0], d.textbbox((x, y), lines[0], font=big)))
    y += size + 20
    keep = True
    for line in lines[1:]:
        if y > h - 20:
            break
        d.text((x, y), line, font=f, fill=(20, 20, 20))
        #keep only header lines up to Challenge
        if keep:
            boxes.append((line, d.textbbox((x, y), line, font=f)))
        if line.startswith("Challenge"):
            keep = False
        y += int(size * 1.5)
    #blur and noise
    img = img.filter(ImageFilter.GaussianBlur(random.uniform(0, 1.2)))
    arr = np.asarray(img, dtype=np.float32) + np.random.normal(0, random.uniform(0, 8), (h, w, 3))
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)), boxes

def label(m):
    return {"name": m["name"], "ac": ac_of(m), "hp": m["hit_points"],
            "abilities": [m[k] for k in KEYS], "cr": m["challenge_rating"]}

def main(n):
    monsters = json.load(open(SRC))
    #split by monster so test monsters never appear in train
    random.Random(0).shuffle(monsters)
    cut = int(len(monsters) * 0.8)
    for split, ms, count in [("train", monsters[:cut], n), ("test", monsters[cut:], n // 4)]:
        os.makedirs(f"data/{split}/lines", exist_ok=True)
        pages = open(f"data/{split}/labels.jsonl", "w")
        lines = open(f"data/{split}/lines.jsonl", "w")
        for i in range(count):
            m = ms[i % len(ms)]
            img, boxes = render(m)
            file = f"{i:05d}.jpg"
            img.save(f"data/{split}/{file}", quality=random.randint(40, 90))
            pages.write(json.dumps({"file": file, **label(m)}) + "\n")
            #one crop per header line
            for j, (text, b) in enumerate(boxes):
                crop = img.crop((int(b[0]) - 3, int(b[1]) - 3, int(b[2]) + 3, int(b[3]) + 3))
                path = f"lines/{i:05d}_{j}.jpg"
                crop.save(f"data/{split}/{path}", quality=random.randint(40, 90))
                lines.write(json.dumps({"file": path, "text": text}) + "\n")
        pages.close()
        lines.close()

if __name__ == "__main__":
    main(int(sys.argv[1]))
