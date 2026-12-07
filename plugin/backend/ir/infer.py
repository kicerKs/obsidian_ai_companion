import difflib, json, os, re, sys
import numpy as np
import torch
from PIL import Image

#works as a package (API) and as a script (console)
try:
    from .crnn import CRNN
except ImportError:
    from crnn import CRNN

HERE = os.path.dirname(os.path.abspath(__file__))
H = 32
LABELS = ["Armor Class", "Hit Points", "Speed", "Skills", "Resistances", "Damage Resistances",
          "Damage Vulnerabilities", "Immunities", "Damage Immunities", "Condition Immunities",
          "Senses", "Languages", "Challenge"]
SIZES = ["Tiny", "Small", "Medium", "Large", "Huge", "Gargantuan"]
KEYS = ["STR", "DEX", "CON", "INT", "WIS", "CHA"]
SMALL = {"of", "the", "and", "in", "a", "an", "to", "for", "on"}

_model, _chars = None, None

def load_model():
    #load the weights once, on first use
    global _model, _chars
    if _model is None:
        _chars = json.load(open(os.path.join(HERE, "chars.json"), encoding="utf-8"))
        m = CRNN(len(_chars) + 1)
        m.load_state_dict(torch.load(os.path.join(HERE, "crnn.pt"), map_location="cpu"))
        m.eval()
        _model = m
    return _model, _chars

def find_lines(img, min_h):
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
    model, chars = load_model()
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

def scores_from(row):
    #the score is the number before each parenthesis
    return [int(s) for s in re.findall(r"(\d{1,2})\s*\(", row)]

def find_abilities(lines):
    def pack(names, scores):
        #modifier is computed from the score
        return {k: {"score": s, "mod": (s - 10) // 2} for k, s in zip(names, scores) if 1 <= s <= 30}
    for i, line in enumerate(lines):
        up = line.upper()
        #label row followed by a row of "score (mod)" cells
        if sum(k in up for k in KEYS) >= 3 and not any(c.isdigit() for c in line) and i + 1 < len(lines):
            sc = scores_from(lines[i + 1])
            if len(sc) == 6:
                return pack(KEYS, sc)
        #MOD SAVE header followed by two rows of three abilities
        if "SAVE" in up and i + 2 < len(lines):
            out = {}
            for row, names in zip(lines[i + 1:i + 3], (KEYS[:3], KEYS[3:])):
                found = re.findall(r"[A-Za-z]{1,4}\s*(\d\s?\d?)\s*[-+]", row)
                if len(found) == 3:
                    out.update(pack(names, [int(s.replace(" ", "")) for s in found]))
            if out:
                return out
    #fallback: label and score in one line
    found = re.findall(r"(STR|DEX|CON|INT|WIS|CHA)\s*(\d{1,2})", " ".join(lines))
    return pack([k for k, _ in found], [int(s) for _, s in found])

def fix_name(name):
    #small capitals are read inconsistently, so use title case
    letters = [c for c in name if c.isalpha()]
    if sum(c.isupper() for c in letters) * 2 <= len(letters):
        return name
    words = re.split(r"(\s+)", name.lower())
    return "".join(w if w.isspace() or (i and w in SMALL) else w[:1].upper() + w[1:] for i, w in enumerate(words))

def parse(lines):
    #first line per label wins
    fields = {}
    for line in lines:
        lab = label_of(line)
        if lab and lab not in fields:
            fields[lab] = line
    def rest(*labs):
        for lab in labs:
            if lab in fields:
                return fields[lab][len(lab):].strip()
        return None
    hp = fields.get("Hit Points", "")
    dice = re.search(r"\((\d+d\d+[^)]*)", hp)
    cr = fields.get("Challenge", "")
    return {"name": fix_name(lines[0]), "type_line": lines[1] if len(lines) > 1 else "",
            "ac": number(fields.get("Armor Class")), "hp": number(hp),
            "hit_dice": dice.group(1) if dice else None, "speed": rest("Speed"),
            "abilities": find_abilities(lines), "skills": rest("Skills"),
            "resistances": rest("Resistances", "Damage Resistances"),
            "vulnerabilities": rest("Damage Vulnerabilities"),
            "immunities": rest("Immunities"), "damage_immunities": rest("Damage Immunities"),
            "condition_immunities": rest("Condition Immunities"),
            "senses": rest("Senses"), "languages": rest("Languages"), "cr": number(cr),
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
    size, kind, align = split_type(d["type_line"])
    #2024 puts both immunity kinds in one line, separated by a semicolon
    dmg, _, cond = (d["immunities"] or "").partition(";")
    dmg = d["damage_immunities"] or dmg
    cond = d["condition_immunities"] or cond
    rows = [("layout", "Basic 5e Layout"), ("image", f"[[{image}]]"), ("name", d["name"]),
            ("size", size), ("type", kind), ("alignment", align), ("ac", d["ac"]), ("hp", d["hp"]),
            ("hit_dice", d["hit_dice"]), ("speed", d["speed"]),
            ("stats", [ab[k]["score"] if k in ab else 10 for k in KEYS]),
            ("senses", d["senses"]), ("languages", d["languages"]),
            ("damage_vulnerabilities", (d["vulnerabilities"] or "").lower()),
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
    #skills are a list of name: bonus
    skills = re.findall(r"([A-Za-z][A-Za-z ]*?)\s*([+-]\d+)", d["skills"] or "")
    if skills:
        out.append("skillsaves:")
        out += [f"  - {k.strip().lower()}: {int(v)}" for k, v in skills]
    return "\n".join(out + ["```"])

def read_statblock(img, min_h=None, image_name="image.png", name=None):
    img = img.convert("RGB")
    #default line height scales with the image (heuristic from one example)
    if min_h is None:
        min_h = max(8, int(img.height * 0.019))
    lines = []
    #read lines top to bottom, stop at the XP line
    for box in find_lines(img, min_h):
        text = read(img.crop(box)).strip()
        #skip separators read as 1-2 characters
        if len(text) < 3:
            continue
        lines.append(text)
        if "XP" in text:
            break
    if not lines:
        raise ValueError("no text lines found")
    data = parse(lines)
    if name:
        data["name"] = name
    missing = [k for k in KEYS if k not in data["abilities"]]
    return {"lines": lines, "data": data, "missing_abilities": missing,
            "statblock": to_statblock(data, image_name)}

if __name__ == "__main__":
    path = sys.argv[1]
    min_h = int(sys.argv[2]) if len(sys.argv) > 2 else None
    name = sys.argv[3] if len(sys.argv) > 3 else None
    res = read_statblock(Image.open(path), min_h, os.path.basename(path), name)
    print("\n".join(res["lines"]))
    if res["missing_abilities"]:
        print("missing abilities (set to 10):", res["missing_abilities"])
    base = path.rsplit(".", 1)[0]
    json.dump(res["data"], open(base + "_out.json", "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    open(base + "_out.md", "w", encoding="utf-8").write(res["statblock"])