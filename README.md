# Comment page

Draw, highlight and write comments on a PDF in the browser, then let your AI agent read the marks and change the LaTeX source.

1. The page shows the pages of the PDF, with one line of tools at the top: pen, highlighter, comment, eraser, undo, zoom, search and a list of all marks. It works with a mouse, a finger or a pen.
2. You mark what you want changed and press "Send to Claude", or write "look" to the agent.
3. The agent lists the marks with the words next to them, and looks at the new drawings on one or two pictures that show only the marked parts (typed comments need none), changes the source and rebuilds the PDF.
4. The page shows the new PDF by itself, and the agent closes the marks with a short reply.

The local version can also do this:

- "Send to Claude" can be pressed while Claude is busy. The page keeps the request until Claude is ready, and a second press cancels it.
- After a rebuild the new and changed words are marked, and you can step through them and see what was there before. Figures are not compared.
- If a mark is unclear, the agent can ask beside it, and you answer there.
- You can ask for a review. The agent puts its own comments on the PDF, and you accept, dismiss or answer each one.

The PDF itself is never changed.

## Which version

| | `local/` | `hosted/` |
|---|---|---|
| For | any agent that can run programs on your computer | Claude in the cloud, without access to your computer |
| The page is | served by a small Python program to your computer only | a private Claude artifact |
| The marks are kept in | the project folder, `comment_page/comments/` | the database of the artifact |
| Instructions for the agent | `local/SKILL.md` | `hosted/prompt.md` |

Take `local/` if you are not sure. `hosted/` needs the database of Claude artifacts, so it does not work with other agents.

## What it needs

- Python 3.9 or newer with Pillow: `pip install pillow`
- The poppler tools `pdftotext`, `pdftoppm` and `pdfinfo`. Linux: `apt-get install poppler-utils`. macOS: `brew install poppler`. Windows: TeX Live has them and is found by itself in `C:/texlive`; otherwise install poppler and add it to the PATH. The `pdftotext` of Xpdf does not work.
- An agent that can look at pictures; otherwise it can read only the typed comments.

## Install it as a Claude plugin

In Claude Code:

```
/plugin marketplace add mengqilu26-ops/comment-page
/plugin install comment-page@comment-page
```

Then ask for a comment page for your paper. The programs under "What it needs" are still needed.

## Set up the local version by hand

[SETUP.md](SETUP.md) explains every step. In short, give your agent this message:

> Read `local/SKILL.md` in this folder. Remember it as the way to open a comment page and what to do when I write "look". Then open a comment page for my paper `<path to the PDF>`; its source is `<path to the .tex file>`.

To try it by hand:

```
python local/setup.py --project "my paper" --add "my paper/paper.pdf" "My paper"
python local/server.py --project "my paper"
```

Open the address that it prints. You can also leave out `--add` and drop a PDF on the page, or choose it with the folder button; a copy is then kept in `comment_page/pdfs/`. After you have drawn something, this lists the marks and draws them:

```
python local/read_comments.py --project "my paper" --out marks
```

## Files

- `local/setup.py` prepares a project, `server.py` serves the page `index.html` and stores the marks, `links.py` reads the links of the PDF, `changes.py` compares two versions, `read_comments.py` lists, draws and closes the marks and puts questions and review comments on the page, `wait.py` waits for the button "Send to Claude" or the one for a review.
- `.claude-plugin/` makes the folder `local` a Claude plugin.
- `hosted/comment_page.py` builds the page from `comment_page.html` and reads the marks. `make_template.py` makes `comment_page.html` from `local/index.html`; run it after a change of that page: `python hosted/make_template.py local/index.html hosted/comment_page.html`.

Developed and used on Windows; macOS and Linux should work but have not been tested.
