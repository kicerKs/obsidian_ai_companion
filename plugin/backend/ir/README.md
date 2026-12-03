# Stat block reader

Reads an image of a D&D 5e (2024 layout) stat block and writes a JSON file and a Fantasy Statblocks block for Obsidian.

A small CRNN model (PyTorch, CPU only) reads the text lines of the header. A parser turns the lines into fields. The model is trained on synthetic lines rendered from the SRD monster data.

## What it reads

Name, size and type, Armor Class, Hit Points, Speed, the six ability scores, resistances, immunities, senses, languages and challenge rating. Traits and actions are not read yet.

## Requirements

Git and uv (https://docs.astral.sh/uv/). Pip is not needed. No GPU is needed. Training needs TrueType fonts in /usr/share/fonts (Linux).

## Commands

All commands are run from this folder (plugin/backend/ir). In the steps below RUN stands for this prefix:

uv run --no-project --index https://download.pytorch.org/whl/cpu --index-strategy unsafe-best-match --with torch --with pillow --with numpy python

## Steps

1. If crnn.pt and chars.json are in this folder, skip to step 4. Otherwise train the model (steps 2 and 3).

2. Get the monster data and generate the training lines. The data is a separate repository and is not committed here.

git clone --depth 1 https://github.com/5e-bits/5e-database.git

RUN make_lines.py 8000

This creates the data folder with train and test lines. It prints how many fonts were used.

3. Train the model for a number of epochs.

RUN train.py 12

The best model is saved after every epoch to crnn.pt and chars.json, so stopping with Ctrl+C is safe. If crnn.pt exists and the character set is the same, training continues from it. After changing the generator, delete crnn.pt and chars.json first.

4. Read a stat block image.

RUN infer.py statblock.png 14

Use an image with only the stat block (one column, dark text on a light background, ending at the Challenge line). The number is the minimum text line height in pixels. Raise it if decorative lines are read as text, lower it if text lines are missed.

The result is written next to the image as statblock_out.json and statblock_out.md.

5. Paste the content of the .md file into an Obsidian note. It is a statblock block for the Fantasy Statblocks plugin (Basic 5e layout). The image field points to the image file name, so put the image in the vault under the same name.

## Notes

The model is small and trained on synthetic data, so check the numbers in the result. Ability modifiers are computed from the scores, and missing scores are set to 10 with a warning.

## Files

make_lines.py generates the training lines. train.py trains the model. crnn.py defines the model. infer.py reads an image and writes the output.
