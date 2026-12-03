import json, os, random, sys
import numpy as np
import torch, torch.nn as nn
from PIL import Image
from crnn import CRNN

H, BS = 32, 32
dev = "cuda" if torch.cuda.is_available() else "cpu"
print("device:", dev)
EPOCHS = int(sys.argv[1]) if len(sys.argv) > 1 else 6

def load(split):
    #crop paths with their texts
    rows = [json.loads(l) for l in open(f"data/{split}/lines.jsonl", encoding="utf-8")]
    return [(f"data/{split}/" + r["file"], r["text"]) for r in rows]

train, test = load("train"), load("test")
chars = sorted(set("".join(t for _, t in train + test)))
idx = {c: i + 1 for i, c in enumerate(chars)}   #0 is the CTC blank

def read(path):
    #grayscale, fixed height, normalized
    img = Image.open(path).convert("L")
    img = img.resize((max(8, int(img.width * H / img.height)), H))
    a = np.asarray(img, dtype=np.float32)
    return (a - a.mean()) / (a.std() + 1e-5)

def batch(items):
    imgs = [read(p) for p, _ in items]
    widths = [im.shape[1] for im in imgs]
    #pad to the widest image in the batch
    x = np.zeros((len(imgs), 1, H, max(widths)), dtype=np.float32)
    for k, im in enumerate(imgs):
        x[k, 0, :, :im.shape[1]] = im
    texts = [t for _, t in items]
    tgt = torch.tensor([idx[c] for t in texts for c in t])
    lens = torch.tensor([len(t) for t in texts])
    return torch.from_numpy(x), torch.tensor(widths), tgt, lens, texts

def decode(out, widths):
    #greedy CTC decoding
    best = out.argmax(2)
    res = []
    for row, w in zip(best, widths // 4):
        s, prev = [], 0
        for k in row[:w].tolist():
            if k != prev and k != 0:
                s.append(chars[k - 1])
            prev = k
        res.append("".join(s))
    return res

def edit(a, b):
    #Levenshtein distance
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]

def evaluate(model):
    #exact match and character error rate on the test lines
    model.eval()
    ok, err, total, shown = 0, 0, 0, 0
    with torch.no_grad():
        for i in range(0, len(test), BS):
            x, widths, _, _, texts = batch(test[i:i + BS])
            preds = decode(model(x.to(dev)).cpu(), widths)
            for p, t in zip(preds, texts):
                ok += p == t
                err += edit(p, t)
                total += len(t)
                #show a few mistakes
                if p != t and shown < 3:
                    print("  ", t, "->", p)
                    shown += 1
    return ok / len(test), err / total

model = CRNN(len(chars) + 1).to(dev)
best = 1e9
#continue from the saved model only if the character set is the same
if os.path.exists("crnn.pt") and os.path.exists("chars.json") and json.load(open("chars.json", encoding="utf-8")) == chars:
    model.load_state_dict(torch.load("crnn.pt", map_location=dev))
    best = evaluate(model)[1]
    print(f"resumed, char error {best:.3f}")
opt = torch.optim.Adam(model.parameters(), 1e-3)
ctc = nn.CTCLoss(blank=0, zero_infinity=True)

for epoch in range(EPOCHS):
    model.train()
    #shuffle the sample order
    random.shuffle(train)
    total = 0
    for i in range(0, len(train), BS):
        x, widths, tgt, lens, _ = batch(train[i:i + BS])
        out = model(x.to(dev)).log_softmax(2).permute(1, 0, 2)   #T, B, classes
        loss = ctc(out, tgt, widths // 4, lens)
        opt.zero_grad()
        loss.backward()
        opt.step()
        total += loss.item()
    acc, cer = evaluate(model)
    print(f"epoch {epoch + 1}  loss {total / (len(train) / BS):.3f}  exact {acc:.3f}  char error {cer:.3f}")
    #keep only the best model
    if cer < best:
        best = cer
        torch.save({k: v.cpu() for k, v in model.state_dict().items()}, "crnn.pt")   #saved on cpu so infer.py works anywhere
        json.dump(chars, open("chars.json", "w", encoding="utf-8"))
