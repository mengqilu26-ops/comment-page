# How to set up the comment page

This takes a few minutes and has to be done only once. Your agent must be able to run programs on your computer and to look at pictures.

## 1. Unzip the folder

Put the folder `comment-page` in a place where it can stay, for example in your documents. The program runs from there.

## 2. Install what it needs

**Windows**, in PowerShell:

```
winget install Python.Python.3.12
winget install oschwartz10612.Poppler
```

Close PowerShell, open it again, and run:

```
py -m pip install pillow
```

If you have TeX Live in `C:\texlive`, you can leave out Poppler.

**macOS**, in the Terminal, with [Homebrew](https://brew.sh):

```
brew install poppler
python3 -m pip install pillow
```

**Linux** (Debian, Ubuntu):

```
sudo apt-get install python3 python3-pil poppler-utils
```

If you already have Python 3.9 or newer, you do not need another one. If a step fails, show the error to your agent and let it help you.

## 3. Tell your agent

Restart your agent, so that it finds the new programs. Then give it this message, with your own paths:

> Read `local/SKILL.md` in the folder `<path to comment-page>`. Remember it as the way to open a comment page and what to do when I write "look". Check that Python, Pillow, pdftotext, pdftoppm and pdfinfo work, and tell me if something is missing. Then open a comment page for my paper `<path to the PDF>`. Its source is `<path to the .tex file>`.

With Claude Code you can install it as a plugin instead (see the README). Then you only have to ask for a comment page.

## 4. Use it

1. The page opens in the browser. To open another PDF, drop it on the page or use the folder button (only in the local version). Choose a tool at the top: pen, highlighter or speech bubble. The arrow is for scrolling and for the links of the PDF.
2. Draw on the paper or write comments. They are saved by themselves.
3. Press "Send to Claude" (the dot is green when Claude is waiting; otherwise your marks are sent when it is ready) or write "look" to your agent. It reads your marks, changes the source and builds the PDF again.
4. The page shows the new PDF after a few seconds. The changed words are green; press Done at the bottom to hide them. Finished marks are in the list at the upper right, under Done.
5. To get comments from Claude, press the sheet icon next to "Send to Claude", then accept or dismiss each one and send.

Your paper and your marks stay in your own folder, and the page can be opened only on your computer. What your agent reads goes to your agent as usual.

## If something does not work

- **"The comment page is not running":** ask your agent to open the page again. Your marks are kept.
- **No pages are shown, or "no pages":** `pdftotext` is missing or is the one of Xpdf. Install Poppler as in step 2.
- **The agent does not understand your handwriting:** use the speech bubble and type the comment.
- **Your agent has no access to your computer:** for Claude in the cloud, use the folder `hosted` with the text in `hosted/prompt.md`. Other cloud agents cannot use the page.
