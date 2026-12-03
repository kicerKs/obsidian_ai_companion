import difflib, json, os, re, sys
import numpy as np
import torch
from PIL import Image
from crnn import CRNN

H = 32
LABELS = ["Armor Class", "Hit Points", "Speed", "Resistances", "Immunities", "Senses", "Languages", "Challenge"]
SIZES = ["Tiny", "Small", "Medium", "Large", "Huge", "Gargantuan"]
KEYS = ["STR", "DEX", "CON", "INT", "WIS", "CHA"]

chars = json.load(open("chars.json"))
model = CRNN(len(chars) + 1)
model.load_state_dict(torch.load("crnn.pt"))
model.eval()

def find_lines(img, min_h=8):
    #rows with dark pixels form a text line
    dark = np.asarray(img.convert("L")) < 120
    rows = dark.sum(axis=1) > 1
    out, start = [], None
    for y, r in enumerate(list(rows) + [False]):
        if r and start is None:
            start = y
        if not r and start is not None:
            cols = np.where(dark[start:y].any(axis=0))[0]
            if y - start >= min_h:
                out.append((max(cols[0] - 3, 0), max(start - 3, 0), cols[-1] + 3, y + 3))
            start = None
    return out

def read(crop):
    #same preprocessing as in training
    crop = crop.convert("L")
    crop = crop.resize((max(8, int(crop.width * H / crop.height)), H))
    a = np.asarray(crop, dtype=np.float32)
    a = (a - a.mean()) / (a.std() + 1e-5)
    with torch.no_grad():
        best = model(torch.from_numpy(a)[None, None])[0].argmax(1).tolist()
    #greedy CTC decoding
    s, prev = [], 0
    for k in best:
        if k != prev and k != 0:
            s.append(chars[k - 1])
        prev = k
    return "".join(s)

def label_of(line):
    #closest known label at the start of the line
    best, top = None, 0.6
    for lab in LABELS:
        r = difflib.SequenceMatcher(None, line[:len(lab)].lower(), lab.lower()).ratio()
        if r > top:
            best, top = lab, r
    return best

def number(s):
    #first number in a string
    m = re.search(r"\d[\d,]*", s or "")
    return m.group(0) if m else None

def parse(lines):
    #first line per label wins
    fields = {}
    for line in lines:
        lab = label_of(line)
        if lab and lab not in fields:
            fields[lab] = line
    def rest(lab):
        return fields[lab][len(lab):].strip() if lab in fields else None
    #ability rows come after the SAVE header: STR DEX CON, then INT WIS CHA
    abilities = {}
    head = next((i for i, l in enumerate(lines) if "SAVE" in l.upper()), None)
    if head is not None:
        for row, names in zip(lines[head + 1:head + 3], (KEYS[:3], KEYS[3:])):
            found = re.findall(r"[A-Za-z]{1,4}\s*(\d\s?\d?)\s*[-+]", row)
            if len(found) == 3:
                for k, s in zip(names, found):
                    score = int(s.replace(" ", ""))
                    if 1 <= score <= 30:
                        abilities[k] = {"score": score, "mod": (score - 10) // 2}
    #fallback to labels if the table was not found
    if not abilities:
        text = " ".join(lines)
        for k, s in re.findall(r"(STR|DEX|CON|INT|WIS|CHA)\s*(\d[\d ]{0,2})", text):
            score = int(s.replace(" ", ""))
            if 1 <= score <= 30:
                abilities[k] = {"score": score, "mod": (score - 10) // 2}
    hp = fields.get("Hit Points", "")
    dice = re.search(r"\((\d+d\d+[^)]*)", hp)
    cr = fields.get("Challenge", "")
    return {"name": lines[0], "type_line": lines[1] if len(lines) > 1 else "",
            "ac": number(fields.get("Armor Class")), "hp": number(hp),
            "hit_dice": dice.group(1) if dice else None, "speed": rest("Speed"),
            "abilities": abilities, "resistances": rest("Resistances"),
            "immunities": rest("Immunities"), "senses": rest("Senses"),
            "languages": rest("Languages"), "cr": number(cr),
            "xp": number(cr.split("(")[-1]) if cr else None}

def split_type(line):
    #"Gargantuan Swarm of Tiny Beasts, Party, Unaligned"
    parts = [p.strip() for p in line.split(",")]
    size, _, kind = parts[0].partition(" ")
    size = (difflib.get_close_matches(size, SIZES, 1, 0.6) or [size])[0]
    return size, kind.lower(), (parts[-1].lower() if len(parts) > 1 else "")

def q(s):
    #quoted YAML string
    return json.dumps(s, ensure_ascii=False)

def to_statblock(d, image):
    ab = d["abilities"]
    missing = [k for k in KEYS if k not in ab]
    if missing:
        print("missing abilities (set to 10):", missing)
    size, kind, align = split_type(d["type_line"])
    #damage and condition immunities are separated by a semicolon
    dmg, _, cond = (d["immunities"] or "").partition(";")
    rows = [("layout", "Basic 5e Layout"), ("image", f"[[{image}]]"), ("name", d["name"]),
            ("size", size), ("type", kind), ("alignment", align), ("ac", d["ac"]), ("hp", d["hp"]),
            ("hit_dice", d["hit_dice"]), ("speed", d["speed"]),
            ("stats", [ab[k]["score"] if k in ab else 10 for k in KEYS]),
            ("senses", d["senses"]), ("languages", d["languages"]),
            ("damage_resistances", (d["resistances"] or "").lower()),
            ("damage_immunities", dmg.strip().lower()),
            ("condition_immunities", cond.strip().lower()), ("cr", d["cr"])]
    out = ["```statblock"]
    for k, v in rows:
        if v in (None, ""):
            continue
        #digits become numbers, text is quoted
        if isinstance(v, str) and v.replace(",", "").isdigit():
            v = int(v.replace(",", ""))
        out.append(f"{k}: {v if isinstance(v, (int, list)) else q(v)}")
    return "\n".join(out + ["```"])

if __name__ == "__main__":
    path = sys.argv[1]
    min_h = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    img = Image.open(path).convert("RGB")
    lines = []
    #read lines top to bottom, stop at the XP line
    for box in find_lines(img, min_h):
        text = read(img.crop(box)).strip()
        #skip separators read as 1-2 characters
        if len(text) < 3:
            continue
        lines.append(text)
        print(text)
        if "XP" in text:
            break
    if not lines:
        sys.exit("no lines found, try a lower min height")
    data = parse(lines)
    base = path.rsplit(".", 1)[0]
    json.dump(data, open(base + "_out.json", "w"), indent=2)
    open(base + "_out.md", "w").write(to_statblock(data, os.path.basename(path)))
