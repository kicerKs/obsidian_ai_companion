import glob, json, os, random, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

SRC = "5e-database/src/2024/en/5e-SRD-Monsters.json"
DMG = ["Bludgeoning", "Piercing", "Slashing", "Fire", "Cold", "Poison", "Acid", "Necrotic", "Radiant", "Thunder"]
COND = ["Charmed", "Dazed", "Frightened", "Paralyzed", "Petrified", "Poisoned", "Prone", "Restrained", "Stunned"]
SIZES = ["Tiny", "Small", "Medium", "Large", "Huge", "Gargantuan"]
TYPES = ["Beast", "Undead", "Dragon", "Fiend", "Swarm of Tiny Beasts", "Humanoid", "Giant"]
ALIGN = ["Unaligned", "Neutral", "Lawful Evil", "Chaotic Good"]
LANG = ["—", "Common", "Common, Draconic", "Elvish, Sylvan", "Understands Common but can't speak"]

def glyph(f, c):
    #rendered pixels of one character
    img = Image.new("L", (48, 48), 0)
    ImageDraw.Draw(img).text((4, 0), c, font=f, fill=255)
    return img.tobytes()

def has_latin(path):
    #font must draw letters and digits differently from a missing glyph
    try:
        f = ImageFont.truetype(path, 32)
    except OSError:
        return False
    missing = glyph(f, "\U0010fffd")
    return all(glyph(f, c) != missing and any(glyph(f, c)) for c in "AQg0+-(),;—")

FONTS = [p for p in sorted(glob.glob("/usr/share/fonts/**/*.ttf", recursive=True)) if has_latin(p)]

def num(a, b):
    return random.randint(a, b)

def gap(a, b):
    return " " * num(a, b)

def ability_row(names):
    #score, mod and save like in the 2024 table
    cells = []
    for n in names:
        s = num(1, 30)
        m = (s - 10) // 2
        save = m + random.choice([0, 0, 2, 3])
        cells.append(f"{n} {s}{gap(1, 4)}{m:+d}{gap(1, 4)}{save:+d}")
    return gap(2, 12).join(cells)

def make_text(name):
    r = num(0, 12)
    if r == 0: return name
    if r == 1: return f"{random.choice(SIZES)} {random.choice(TYPES)}, {random.choice(ALIGN)}"
    if r == 2: return f"Armor Class {num(8, 25)}{gap(3, 60)}Initiative {num(-3, 12):+d} ({num(1, 30)})"
    if r == 3: return f"Hit Points {num(1, 400)} ({num(1, 30)}d{random.choice([4, 6, 8, 10, 12, 20])}+{num(0, 60)})"
    if r == 4: return f"Speed {num(5, 60)} ft." + random.choice(["", f", Fly {num(10, 120)} ft.", f", Swim {num(10, 60)} ft."])
    if r == 5: return ability_row(["STR", "DEX", "CON"])
    if r == 6: return ability_row(["INT", "WIS", "CHA"])
    if r == 7: return gap(4, 10).join(["MOD SAVE"] * 3)
    if r == 8: return "Resistances " + ", ".join(random.sample(DMG, num(1, 4)))
    if r == 9: return "Immunities " + ", ".join(random.sample(DMG, num(1, 2))) + "; " + ", ".join(random.sample(COND, num(1, 4)))
    if r == 10: return f"Senses Blindsight {num(10, 120)} ft., Passive Perception {num(8, 25)}"
    if r == 11: return f"Languages {random.choice(LANG)}"
    return f"Challenge {num(0, 30)} ({num(10, 99999):,} XP){gap(3, 40)}Proficiency Bonus +{num(2, 9)}"

def render(text):
    f = ImageFont.truetype(random.choice(FONTS), num(18, 34))
    l, t, r, b = f.getbbox(text)
    pad = num(3, 8)
    #light background in a random tint
    base = num(215, 255)
    bg = (base - num(0, 25), base, base - num(0, 40))
    img = Image.new("RGB", (r - l + 2 * pad, b - t + 2 * pad), bg)
    ImageDraw.Draw(img).text((pad - l, pad - t), text, font=f, fill=(num(0, 60), num(0, 40), num(0, 40)))
    #stretch, blur and noise
    img = img.resize((int(img.width * random.uniform(0.9, 1.1)), img.height))
    img = img.filter(ImageFilter.GaussianBlur(random.uniform(0, 1.0)))
    a = np.asarray(img, dtype=np.float32) + np.random.normal(0, random.uniform(0, 8), (img.height, img.width, 3))
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))

def main(n):
    names = [m["name"] for m in json.load(open(SRC))]
    #split names so test names are unseen
    random.Random(0).shuffle(names)
    cut = int(len(names) * 0.8)
    for split, ns, count in [("train", names[:cut], n), ("test", names[cut:], n // 5)]:
        os.makedirs(f"data/{split}/lines", exist_ok=True)
        with open(f"data/{split}/lines.jsonl", "w") as out:
            for i in range(count):
                text = make_text(random.choice(ns))
                path = f"lines/{i:05d}.jpg"
                render(text).save(f"data/{split}/{path}", quality=num(50, 95))
                #the label keeps single spaces
                out.write(json.dumps({"file": path, "text": " ".join(text.split())}, ensure_ascii=False) + "\n")
    print("fonts:", len(FONTS))

if __name__ == "__main__":
    main(int(sys.argv[1]))  main(int(sys.argv[1]))
