import difflib, json, os, re, sys
import numpy as np
import torch
from PIL import Image
from crnn import CRNN

H = 32

# Kanoniczne nazwy pól i ich możliwe etykiety na początku linii
LABEL_ALIASES = {
    "Armor Class": ["Armor Class", "AC"],
    "Hit Points": ["Hit Points", "HP"],
    "Speed": ["Speed"],
    "Skills": ["Skills"],
    "Resistances": ["Resistances"],
    "Damage Resistances": ["Damage Resistances"],
    "Damage Vulnerabilities": ["Damage Vulnerabilities"],
    "Immunities": ["Immunities"],
    "Damage Immunities": ["Damage Immunities"],
    "Condition Immunities": ["Condition Immunities"],
    "Senses": ["Senses"],
    "Languages": ["Languages"],
    "Challenge": ["Challenge", "CR"],
}

# Pola, których tekst może przechodzić do kolejnych linii
WRAP_FIELDS = {
    "Skills",
    "Resistances",
    "Damage Resistances",
    "Damage Vulnerabilities",
    "Immunities",
    "Damage Immunities",
    "Condition Immunities",
    "Senses",
    "Languages",
    "Challenge",
}

SIZES = ["Tiny", "Small", "Medium", "Large", "Huge", "Gargantuan"]
KEYS = ["STR", "DEX", "CON", "INT", "WIS", "CHA"]
SMALL = {"of", "the", "and", "in", "a", "an", "to", "for", "on"}

chars = json.load(open("chars.json", encoding="utf-8"))
model = CRNN(len(chars) + 1)
model.load_state_dict(torch.load("crnn.pt", map_location="cpu"))
model.eval()


def find_lines(img, min_h=8, dark_thresh=145):
    # Wiersze z ciemnymi pikselami tworzą linię tekstu
    gray = np.asarray(img.convert("L"))
    dark = gray < dark_thresh
    rows = dark.sum(axis=1) > 1
    out, start = [], None
    for y, r in enumerate(list(rows) + [False]):
        if r and start is None:
            start = y
        if not r and start is not None:
            cols = np.where(dark[start:y].any(axis=0))[0]
            if len(cols) > 0 and (y - start) >= min_h:
                out.append((
                    max(int(cols[0]) - 3, 0),
                    max(int(start) - 3, 0),
                    min(int(cols[-1]) + 3, img.width),
                    min(int(y) + 3, img.height),
                ))
            start = None
    return out


def scores_from(row):
    return [int(s) for s in re.findall(r"(\d{1,2})\s*\(", row)]


def find_abilities(lines):
    def pack(names, scores):
        return {
            k: {"score": s, "mod": (s - 10) // 2}
            for k, s in zip(names, scores)
            if 1 <= s <= 30
        }

    for i, line in enumerate(lines):
        up = line.upper()
        # Wiersz nazw cech, po którym następuje wiersz "wartość (mod)"
        if sum(k in up for k in KEYS) >= 3 and not any(c.isdigit() for c in line) and i + 1 < len(lines):
            sc = scores_from(lines[i + 1])
            if len(sc) == 6:
                return pack(KEYS, sc)

        # Nagłówek MOD SAVE i dwa wiersze po 3 cechy
        if "SAVE" in up and i + 2 < len(lines):
            out = {}
            for row, names in zip(lines[i + 1:i + 3], (KEYS[:3], KEYS[3:])):
                found = re.findall(r"[A-Za-z]{1,4}\s*(\d\s?\d?)\s*[-+]", row)
                if len(found) == 3:
                    out.update(pack(names, [int(s.replace(" ", "")) for s in found]))
            if out:
                return out

    # Fallback: nazwa cechy i liczba w tym samym ciągu
    found = re.findall(r"\b(STR|DEX|CON|INT|WIS|CHA)\b\s*(\d{1,2})", " ".join(lines))
    return pack([k for k, _ in found], [int(s) for _, s in found])


def read(crop):
    crop = crop.convert("L")
    crop = crop.resize((max(8, int(crop.width * H / max(1, crop.height))), H))
    a = np.asarray(crop, dtype=np.float32)
    a = (a - a.mean()) / (a.std() + 1e-5)
    with torch.no_grad():
        best = model(torch.from_numpy(a)[None, None])[0].argmax(1).tolist()
    s, prev = [], 0
    for k in best:
        if k != prev and k != 0:
            s.append(chars[k - 1])
        prev = k
    return "".join(s)


def match_label(line, top=0.72):
    """
    Zwraca (kanoniczna_etykieta, dopasowany_prefiks_z_linii) lub (None, None).
    """
    stripped = line.lstrip()
    if not stripped:
        return None, None
    first_tok = stripped.split(" ", 1)[0]
    if first_tok.endswith(","):
        return None, None

    # Najpierw dokładne dopasowanie krótkich etykiet typu AC, HP, CR
    m = re.match(r"^(AC|HP|CR)(?=\s+\d|\s*:|\s*$)", stripped, flags=re.IGNORECASE)
    if m:
        tok_up = m.group(1).upper()
        canon = {"AC": "Armor Class", "HP": "Hit Points", "CR": "Challenge"}[tok_up]
        return canon, m.group(0)

    best_canon, best_prefix, best_score = None, None, top
    for canon, aliases in LABEL_ALIASES.items():
        for alias in aliases:
            if len(alias) <= 2:
                continue
            # Weź prefiks o długości etykiety (z małym marginesem na literówki OCR)
            prefix = stripped[:len(alias)]
            score = difflib.SequenceMatcher(None, prefix.lower(), alias.lower()).ratio()
            # Wymagaj, aby po etykiecie była spacja, koniec linii lub znak interpunkcyjny
            after_idx = len(alias)
            after_ok = (
                after_idx >= len(stripped)
                or not stripped[after_idx].isalpha()
            )
            if after_ok and score > best_score:
                best_canon, best_prefix, best_score = canon, prefix, score

    return best_canon, best_prefix


def is_continuation_line(line):
    """Sprawdza, czy linia wygląda na dalszy ciąg poprzedniego pola."""
    s = line.strip()
    if not s:
        return False
    if match_label(s)[0] is not None:
        return False
    up = s.upper()
    if sum(k in up for k in KEYS) >= 3 and not any(c.isdigit() for c in s):
        return False
    if "MOD SAVE" in up:
        return False
    if re.match(r"^(STR|DEX|CON|INT|WIS|CHA)\b\s*\d", up):
        return False
    return True


def number(s):
    m = re.search(r"\d[\d,]*", s or "")
    return m.group(0) if m else None


def fix_name(name):
    letters = [c for c in name if c.isalpha()]
    if not letters:
        return name.strip()
    if sum(c.isupper() for c in letters) * 2 <= len(letters):
        return name.strip()
    words = re.split(r"(\s+)", name.strip().lower())
    return "".join(
        w if w.isspace() or (i and w in SMALL) else w[:1].upper() + w[1:]
        for i, w in enumerate(words)
    )


def parse_ac(ac_raw):
    """
    Wyciąga wartość liczbową AC oraz opcjonalny opis w nawiasie / po liczbie
    (ignorując np. 'Initiative +4 (14)').
    """
    if not ac_raw:
        return None, None
    # Jeśli po liczbie AC występuje 'Initiative', utnij ten fragment
    cleaned = re.split(r"\bInitiative\b", ac_raw, maxsplit=1, flags=re.IGNORECASE)[0].strip()
    val = number(cleaned)
    paren = re.search(r"\(([^)]+)\)", cleaned)
    if paren:
        note = paren.group(1).strip()
    else:
        after_num = re.sub(r"^\s*\d[\d,]*\s*", "", cleaned).strip(" ,;-")
        note = after_num or None
    return val, note


def looks_like_type_line(line):
    low = line.lower()
    if any(s.lower() in low for s in SIZES):
        return True
    if "," in line and match_label(line)[0] is None:
        return True
    return False


def parse(lines):
    raw_values = {}
    current_field = None

    for idx, line in enumerate(lines):
        if idx == 0:
            continue
        lab, prefix = match_label(line)
        if lab is not None:
            rest_text = line[len(prefix):].strip(" :")
            if lab not in raw_values:
                raw_values[lab] = rest_text
                current_field = lab
            else:
                # Jeśli ten sam label pojawi się ponownie, dopisz jeśli jest zawijany
                if lab in WRAP_FIELDS and rest_text:
                    raw_values[lab] = (raw_values[lab] + " " + rest_text).strip()
                current_field = lab
        else:
            # Dołącz zawiniętą linię do bieżącego pola wieloliniowego
            if current_field in WRAP_FIELDS and is_continuation_line(line):
                prev = raw_values.get(current_field, "")
                sep = "" if (prev.endswith("-") or line.lstrip().startswith((",", ";", "+"))) else " "
                raw_values[current_field] = (prev + sep + line.strip()).strip()
            else:
                current_field = None

    # Znajdź type_line (zwykle lines[1], ale z zabezpieczeniem jeśli coś było wyżej)
    type_line = ""
    for cand in lines[1:4]:
        if looks_like_type_line(cand):
            type_line = cand
            break
    if not type_line and len(lines) > 1 and match_label(lines[1])[0] is None:
        type_line = lines[1]

    ac_raw = raw_values.get("Armor Class", "")
    ac_val, ac_note = parse_ac(ac_raw)

    hp_raw = raw_values.get("Hit Points", "")
    dice = re.search(r"\((\d+d\d+[^)]*)", hp_raw)

    cr_raw = raw_values.get("Challenge", "")
    xp_match = re.search(r"([\d,]+)\s*XP", cr_raw, flags=re.IGNORECASE)

    return {
        "name": fix_name(lines[0]),
        "type_line": type_line,
        "ac": ac_val,
        "ac_note": ac_note,
        "hp": number(hp_raw),
        "hit_dice": dice.group(1).strip() if dice else None,
        "speed": raw_values.get("Speed") or None,
        "abilities": find_abilities(lines),
        "skills": raw_values.get("Skills") or None,
        "resistances": raw_values.get("Resistances") or raw_values.get("Damage Resistances") or None,
        "vulnerabilities": raw_values.get("Damage Vulnerabilities") or None,
        "immunities": raw_values.get("Immunities") or None,
        "damage_immunities": raw_values.get("Damage Immunities") or None,
        "condition_immunities": raw_values.get("Condition Immunities") or None,
        "senses": raw_values.get("Senses") or None,
        "languages": raw_values.get("Languages") or None,
        "cr": number(cr_raw),
        "xp": xp_match.group(1) if xp_match else (number(cr_raw.split("(")[-1]) if "(" in cr_raw else None),
    }


def split_type(line):
    if not line:
        return "", "", ""
    parts = [p.strip() for p in line.split(",")]
    first_parts = parts[0].split(" ", 1)
    size_cand = first_parts[0]
    kind_cand = first_parts[1] if len(first_parts) > 1 else ""
    size_matches = difflib.get_close_matches(size_cand, SIZES, 1, 0.6)
    size = size_matches[0] if size_matches else size_cand
    align = parts[-1].lower() if len(parts) > 1 else ""
    return size, kind_cand.lower(), align


def q(s):
    return json.dumps(s, ensure_ascii=False)


def to_statblock(d, image):
    ab = d["abilities"]
    missing = [k for k in KEYS if k not in ab]
    if missing:
        print("missing abilities (set to 10):", missing)

    size, kind, align = split_type(d["type_line"])

    dmg, _, cond = (d["immunities"] or "").partition(";")
    dmg = d["damage_immunities"] or dmg
    cond = d["condition_immunities"] or cond

    rows = [
        ("layout", "Basic 5e Layout"),
        ("image", f"[[{image}]]"),
        ("name", d["name"]),
        ("size", size),
        ("type", kind),
        ("alignment", align),
        ("ac", d["ac"]),
        ("hp", d["hp"]),
        ("hit_dice", d["hit_dice"]),
        ("speed", d["speed"]),
        ("stats", [ab[k]["score"] if k in ab else 10 for k in KEYS]),
        ("senses", d["senses"]),
        ("languages", d["languages"]),
        ("damage_vulnerabilities", (d["vulnerabilities"] or "").lower()),
        ("damage_resistances", (d["resistances"] or "").lower()),
        ("damage_immunities", dmg.strip().lower()),
        ("condition_immunities", cond.strip().lower()),
        ("cr", d["cr"]),
    ]

    out = ["```statblock"]
    for k, v in rows:
        if v in (None, ""):
            continue
        if isinstance(v, str) and v.replace(",", "").isdigit():
            v = int(v.replace(",", ""))
        out.append(f"{k}: {v if isinstance(v, (int, list)) else q(v)}")

    skills = re.findall(r"([A-Za-z][A-Za-z ]*?)\s*([+-]\d+)", d["skills"] or "")
    if skills:
        out.append("skillsaves:")
        out += [f"  - {k.strip().lower()}: {int(v)}" for k, v in skills]

    return "\n".join(out + ["```"])


if __name__ == "__main__":
    path = sys.argv[1]
    min_h = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    img = Image.open(path).convert("RGB")
    lines = []

    for box in find_lines(img, min_h):
        text = read(img.crop(box)).strip()
        if len(text) < 2:
            continue
        lines.append(text)
        print(text)
        if re.search(r"\bXP\b", text):
            break

    if not lines:
        sys.exit("no lines found, try a lower min height")

    data = parse(lines)
    if len(sys.argv) > 3:
        data["name"] = sys.argv[3]

    base = path.rsplit(".", 1)[0]
    with open(base + "_out.json", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    with open(base + "_out.md", "w", encoding="utf-8") as f:
        f.write(to_statblock(data, os.path.basename(path)))