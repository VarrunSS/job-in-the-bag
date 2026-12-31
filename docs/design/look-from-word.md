# The look of a Word file

**Status:** built.

## What it is for

A person who has a Word resume or template they like can add it under **Resume look** in **Preferences**. New resumes then take its look: fonts, sizes, colours, margins, spacing, and how the name, headings, dates and bullets are set. The words still come from the bullets and the main resume.

It is not a way to keep a file exactly as it is. `template import` does that, and only for a file that already holds the user's own jobs.

## Ways considered

| Way | For | Against |
|---|---|---|
| **Copy the look into the built-in layout** (chosen) | Works with almost any file, also someone else's resume. One column of plain text, so job sites can read it | A graphic template comes out simpler |
| Fill in the file itself | The closest match | Only works when the file holds the user's jobs. That is `template import` |
| Placeholders in the file | Exact control | The user has to prepare the file by hand |

## Rules

1. **The file is not kept.** Only its look and its name are stored, as plain values in `[look]` in `profile.toml`. So a save, an undo, a clear and a restore cover it with no code of their own, and another person's resume never ends up in the profile folder.
2. **The latest choice wins.** **Built-in look**, **From a Word file** and, when there is one, **My imported layout** (`template import`) exclude each other. Choosing one deletes none of the others.
3. **What cannot be read uses the built-in look**, and the card says which part.
4. **It must stay readable.** Text too pale for white paper gets darker. Sizes and margins outside a sensible range are brought into it. The card says so.
5. **Left out:** the words, the order of sections, columns, tables, text boxes, pictures, macros and links. The paper size stays the one in the profile.
6. **Two pages.** The estimate knows the font, the sizes and the margins. Spacing gets tighter when that saves a page. The text size is never changed for it. The card warns when the longest resume may not fit.
7. **Every way to make a PDF uses it:** Word, LibreOffice, Chrome, Edge, Chromium and typst.
8. **No Word needed.** The file is read with the standard library on every system. The card names a font that is not installed, and says so when neither LibreOffice nor Word on Windows is there, because changes made in a resume's Word file then cannot reach the PDF.
9. **Files it refuses,** leaving the look as it was: old .doc files, files with a password, damaged files, files over 10 MB and files without text.

## How it reads a file

`resume/lookfile.py` works out what each line looks like, from the document defaults, its style and the styles below that, and its own formatting. Google Docs puts nearly everything in the last of these. It then finds the name, the section headings, the job titles with their dates, and the bullets, and takes the commonest formatting of each kind.
