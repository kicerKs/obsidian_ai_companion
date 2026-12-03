import glob, json, os, random, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

SRC = "5e-database/src/2024/en/5e-SRD-Monsters.json"
DMG = ["Bludgeoning", "Piercing", "Slashing", "Fire", "Cold", "Poison", "Acid", "Necrotic", "Radiant", "Thunder"]
COND = ["Charmed", "Dazed", "Frightened", "Paralyzed", "Petrified", "Poisoned", "Prone", "Restrained",
        "Stunned", "Exhaustion", "Blinded", "Deafened", "Grappled", "Incapacitated", "Invisible"]
SIZES = ["Tiny", "Small", "Medium", "Large", "Huge", "Gargantuan"]
TYPES = ["Beast", "Undead", "Dragon", "Fiend", "Swarm of Tiny Beasts", "Humanoid", "Giant"]
ALIGN = ["Unaligned", "Neutral", "Lawful Evil", "Chaotic Good"]
LANG = ["—", "Common", "Common, Draconic", "Elvish, Sylvan", "Understands Common but can't speak"]
SKILLS = ["Acrobatics", "Arcana", "Athletics", "History", "Insight", "Perception", "Sleight of Hand", "Stealth", "Survival"]
ARMOR = ["natural armor", "leather armor", "chain mail", "studded leather", "hide armor"]

def glyph(f, c):
    #rendered pixels of one character
    img = Image.new("L", (48, 48), 0)
    ImageDraw.Draw(img).text((4, 0), c, font=f, fill=255)
    return img.tobytes()

CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+-(),;.—'"

def has_latin(path):
    #font must draw every needed character differently from a missing glyph
    try:
        f = ImageFont.truetype(path, 32)
        missing = glyph(f, "\U0010fffd")
        return all(glyph(f, c) != missing and any(glyph(f, c)) for c in CHARS)
    except Exception:
        return False

BAD = ["wingding", "wingdng", "webding", "symbol", "seguisym", "marlett", "holomdl", "segmdl", "dingbat", "emoji", "mtextra", "bssym"]
DIRS = [r"C:\Windows\Fonts", "/usr/share/fonts", "/System/Library/Fonts", "/Library/Fonts"]

def font_paths():
    #fonts from the system folders that can draw Latin text
    found = []
    for d in DIRS:
        found += glob.glob(os.path.join(d, "**", "*.ttf"), recursive=True)
    return [p for p in sorted(found) if not any(b in p.lower() for b in BAD) and has_latin(p)]

FONTS = font_paths()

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
    r = num(0, 19)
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
    if r == 12: return gap(3, 12).join(["STR", "DEX", "CON", "INT", "WIS", "CHA"])
    if r == 13: return gap(2, 10).join(f"{s} ({(s - 10) // 2:+d})" for s in [num(1, 30) for _ in range(6)])
    if r == 14: return f"Armor Class {num(8, 25)} ({random.choice(ARMOR)})"
    if r == 15: return "Skills " + ", ".join(f"{s} {num(-1, 12):+d}" for s in random.sample(SKILLS, num(1, 3)))
    if r == 16: return "Damage Immunities " + ", ".join(random.sample(DMG, num(1, 3)))
    if r == 17: return "Condition Immunities " + ", ".join(random.sample(COND, num(1, 4)))
    if r == 18: return "Damage Resistances " + ", ".join(random.sample(DMG, num(1, 4)))
    return f"Challenge {num(0, 30)} ({num(10, 99999):,} XP){gap(3, 40)}Proficiency Bonus +{num(2, 9)}"

def small_caps(text, f, small):
    #big first letters, small capitals for the rest
    out = []
    for word in text.split(" "):
        for i, c in enumerate(word):
            big = i == 0 and c.isupper()
            out.append((c if big else c.upper(), f if big else small))
        out.append((" ", small))
    return out[:-1]

def render(text, caps=False):
    path, size = random.choice(FONTS), num(18, 34)
    f = ImageFont.truetype(path, size)
    small = ImageFont.truetype(path, int(size * 0.75))
    parts = small_caps(text, f, small) if caps else [(text, f)]
    l, t, r, b = f.getbbox(text)
    width = int(sum(font.getlength(c) for c, font in parts)) - l
    pad = num(3, 8)
    #light background in a random tint
    base = num(215, 255)
    bg = (base - num(0, 25), base, base - num(0, 40))
    img = Image.new("RGB", (width + 2 * pad, b - t + 2 * pad), bg)
    d = ImageDraw.Draw(img)
    fill = (num(0, 60), num(0, 40), num(0, 40))
    #draw part by part on a shared baseline
    x = pad - l
    for c, font in parts:
        dy = f.getmetrics()[0] - font.getmetrics()[0]
        d.text((x, pad - t + dy), c, font=font, fill=fill)
        x += font.getlength(c)
    #stretch, blur and noise
    img = img.resize((int(img.width * random.uniform(0.9, 1.1)), img.height))
    img = img.filter(ImageFilter.GaussianBlur(random.uniform(0, 1.0)))
    a = np.asarray(img, dtype=np.float32) + np.random.normal(0, random.uniform(0, 8), (img.height, img.width, 3))
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))

def main(n):
    if not FONTS:
        sys.exit("no usable fonts found")
    names = [m["name"] for m in json.load(open(SRC, encoding="utf-8"))]
    #split names so test names are unseen
    random.Random(0).shuffle(names)
    cut = int(len(names) * 0.8)
    for split, ns, count in [("train", names[:cut], n), ("test", names[cut:], n // 5)]:
        os.makedirs(f"data/{split}/lines", exist_ok=True)
        with open(f"data/{split}/lines.jsonl", "w", encoding="utf-8") as out:
            for i in range(count):
                name = random.choice(ns)
                text = make_text(name)
                #name lines are often drawn in small capitals
                caps = text == name and random.random() < 0.6
                path = f"lines/{i:05d}.jpg"
                render(text, caps).save(f"data/{split}/{path}", quality=num(50, 95))
                #small capitals can't be told from upper case, so the label is upper case
                label = text.upper() if caps else text
                out.write(json.dumps({"file": path, "text": " ".join(label.split())}, ensure_ascii=False) + "\n")
    print("fonts:", len(FONTS))

if __name__ == "__main__":
    main(int(sys.argv[1]))