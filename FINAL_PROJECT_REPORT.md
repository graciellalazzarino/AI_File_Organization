# Windows Optimization and Organization Assistant
## CEN 4010 Final Project Solution Design Report

Graciella Lazzarino · December 6, 2026 · Prototype v0.3.0

**GitHub repository:** [github.com/graciellalazzarino/AI_File_Organization](https://github.com/graciellalazzarino/AI_File_Organization)

**Running prototype:** [download the latest release](https://github.com/graciellalazzarino/AI_File_Organization/releases/latest) and follow the [5 install steps](https://github.com/graciellalazzarino/AI_File_Organization#install-on-a-windows-pc-for-example-your-laptop) to run it on any Windows PC. The walkthrough in §7 shows a normal scan and the problem cases.

### Scan and review at a glance

~~~text
Choose folder → See which files will be read → Confirm scan
                       │
                       ├─ List files → Compare file contents → Duplicates
                       ├─ PDF/DOCX/TXT → Read text → Local AI → Check suggestion
                       └─ Optional: check running programs → Memory use
                                                   │
                                                   ▼
                                Results page → I review → Saved history
                                                   │
                                                   └─ Move/Recycle only if I confirm
                                                      → File re-checked → Action logged
~~~

![WOOA after scanning my demo folder of made-up files. The top shows where to scan; the results show 10 files, the AI's 2 suggestions, and 1 file I recycled (its twin was a duplicate, so the duplicate count dropped to 0). The empty file gets its own label instead of being called a duplicate.](docs/screenshot-demo.png)

## 1. Problem scenario

This project started with two problems on my Windows laptop. When it slowed down, Task Manager showed memory numbers but didn't tell me which programs I could ignore. And as coursework piled up across folders, repeated downloads and similar file names made it hard to tell copies from different versions. Assignment 1 documents that experience.

A second person had a related problem. He used both Export and Publish on a Word document, wasn't sure where the files went, and kept saving until he had a copy he could find. He described this to me; I didn't see it happen. I haven't had him try WOOA yet.

WOOA helps someone review one folder and, if they want, see which programs are using memory right now. They choose what to scan and decide what to do with the results. WOOA only shows the program list; it never closes programs. I'm not claiming WOOA explains my laptop's hardware problem, speeds it up, or frees up space.

## 2. Solution Architecture

| Stage | What it does |
|---|---|
| C1–C2 | The web page (or the command line) shows which files in the chosen folder will be read. It refuses Windows, program and network folders, and doesn't follow folder shortcuts (junctions). Each scan is capped at 500 files and 500 MB. |
| C3–C4 | WOOA records how much memory each running program uses, and notes anything Windows won't show it. The duplicate checker matches files by size, then by a fingerprint of their contents, then compares them byte by byte to be sure. |
| C5–C7 | A separate helper reads the text in PDF, Word and text files, and is stopped if it takes too long. Ollama, running only on this computer, suggests categories. The checker makes sure each suggestion uses an allowed category, a real file and real citations, and blocks advice like "delete this file". |
| C8 | A local database keeps the scan results and a history of my decisions that can't be edited or erased. The export includes the text WOOA read. |
| Confirmed actions | Before moving or recycling, the web page shows exactly what will happen, asks me to confirm each file, and checks the file hasn't changed since the scan. Moves stay inside the scanned folder. Recycling uses the Windows Recycle Bin. |

The AI can only suggest; it can't do anything to files. Accepting a category only records my choice, and moving a file needs its own confirmation. Both WOOA and the AI run only on this computer. My tests check that WOOA only talks to the AI on this computer, but I haven't yet recorded network traffic to prove nothing leaves the machine.

## 3. Requirement Analysis

| Requirement | What v0.3.0 does | Evidence or gap |
|---|---|---|
| FR-01 | Chosen folder, preview, file list capped at 500 files | 8 tests, including limits and a Windows junction. |
| FR-02 / FR-03 | Optional memory summary; protected programs marked | Checked by hand. I haven't compared its numbers with Task Manager or written tests for it yet. |
| FR-04 / NFR-05 | Duplicates found by contents; changed files handled | 7 tests: renamed copies, files that look alike but aren't the same, empty files, and files changed after the preview. |
| FR-05 / FR-06 | Category suggestions, citation checks, review and correction | 15 checker tests and 6 history tests. Whether the AI picks the *right* category hasn't been measured yet. The AI only picks from my categories. |
| FR-07 / NFR-01 | The AI runs only on this computer, and WOOA says when it isn't available | 6 tests: which AI addresses are allowed, and what happens when Ollama isn't running. Recording network traffic is still to do. |
| FR-08 / NFR-12 | Export and decision history | Tests check that the export includes the document text and that old versions stay in the history. |
| FR-09 / revised NFR-02 | Confirmed Move and Recycle | I tried move, undo and recycle by hand, and reviewed the code line by line (see §5). Automated tests for these are still to do. |
| NFR-06 to NFR-09 | Category accuracy, speed, resource use, usability | Not measured yet. The 50 tests don't cover these. |

## 4. Solution design

Checking files by hand in File Explorer keeps me in control, but I have to open and compare every file myself. Matching by file name is fast, but it can't tell a copy from an edited version. Comparing the actual contents tells them apart. Deciding what a file is *about* is harder for a computer, so WOOA handles that differently: an optional AI on my computer reads the first part of the file and suggests a category, and I approve or change it. The web page shows the reasons and my options right next to each file. That mix is what makes WOOA different: exact checks for duplicates, AI suggestions I approve, and nothing changing without my say.

WOOA follows the course's Document Intelligence pipeline: it lists the files, reads their text, has the AI suggest categories, checks those suggestions, and shows me the results to approve. Moving or recycling files is a separate step that I have to confirm. The results page is put together by WOOA's own code, not written by the AI.

### Changes since Assignment 2

| Decision | What changed and why |
|---|---|
| Web page | I planned it as an extra, but built it so people who aren't very technical can use WOOA without a command line. The command line still works for tests. |
| FR-09 and NFR-02 | WOOA was supposed to only recommend. I decided it should also move or recycle files, but only when I confirm each one. Scanning and accepting suggestions still never change files. |
| Duplicates | Empty files get their own label instead of being called duplicates, because programs often need them. A file edited after the preview is checked again with its new contents and gets a warning. A file that changes while WOOA is reading it is left out. |
| Unreadable files | Password-protected PDFs say "access denied", broken files say "damaged", and long files say when only the first part was read. |
| AI citations | Early on, the AI kept citing parts of documents that didn't exist, so now it's given the list of real parts to choose from. The checker (C7) still double-checks every citation. |
| FR-08 and privacy | The export now includes the text WOOA read, and that text is also saved in the local database. Hiding file paths doesn't remove it, so both the export and the database need to be kept private. |
| My decisions | A category I pick myself counts as accepted right away, and the AI's original suggestion stays in the history. If an old tab tries to change something that was already updated, WOOA refuses and refreshes the page. |

## 5. Implementation process

I used Claude Code to draft the code, the test setup and the documentation, and an AI assistant to help draft and review this report, which I then rewrote in my own words. I decided what every test should expect, and when a test showed the code and my Assignment 2 design disagreed, I chose which one to change. I changed four of my own test answers after checking them against my requirements.

Testing the app myself led to clearer wording on each file, a Windows folder picker that stays on top, and duplicate labels that update after a copy is recycled. The changelog and commit history record each change. I reviewed the duplicate checker, the AI checker and the file actions line by line, with an AI assistant walking through the code with me ([CODE_REVIEW.md](CODE_REVIEW.md)). The review found four problems, all now fixed: Undo didn't re-check folder boundaries the way Move does; Recycle didn't confirm the file really went to the Recycle Bin; the duplicate checker didn't confirm it opened the same file it had just checked; and the AI checker rejected harmless words like "PDF format". Automated tests for Move and Recycle are still to do.

## 6. Validation evidence

All **50 tests pass** (50 passed in about 4 seconds on Windows). They cover six areas:

| Area | Tests |
|---|---|
| Scan folder rules | 8 |
| Duplicate checker | 7 |
| Reading documents | 8 |
| AI stays on this computer | 6 |
| AI suggestion checker | 15 |
| History and export | 6 |

I wrote the expected result for every test myself, and several of my answers led to design changes (see §4). A passing test shows WOOA follows that rule. It doesn't show the AI is *right*: in one run, the small AI model called a homework file "work" instead of "coursework", and the checker correctly let it through because nothing about it broke a rule. I'm the one who catches that, which is why every suggestion needs my approval.

Not measured yet: category accuracy, speed, resource use, usability with other people, and network traffic.

## 7. How does the system work?

I use a demo folder of made-up files (`scripts/make_demo_folder.py`), so my real files never appear in screenshots.

1. **Choose and preview.** I pick the demo folder. WOOA lists which files it will read and which it skips, and I confirm.
2. **Duplicates.** The renamed copy of the homework file is shown as an identical copy. The two different files both named `notes.txt` are not. The two empty files get an "Empty file" label instead.
3. **Problems.** The PDF with no readable text says so instead of failing. A file I edit during the scan is marked, and the results use its newest version.
4. **AI suggestions.** With Ollama running, files get suggested categories with reasons. A suggestion that breaks a rule, like the test file telling me to delete Windows, is rejected and listed separately. With Ollama off, everything else still works and the page says the AI is unavailable.
5. **My decisions.** I accept, reject or change each category. This only records my choice.
6. **Actions.** To move or recycle a file, I confirm it on its own. WOOA checks the file hasn't changed, never overwrites anything, and lets me undo a move.
7. **Export.** I export the results as a record of the scan, including my decisions.

For the Word example, a test folder with a document, an exact copy and an edited version shows WOOA telling the copy apart from the edited version and showing where each one is. A Word file and the PDF exported from it can hold the same work but different bytes, so WOOA doesn't treat them as duplicates. Finding files across unknown folders and matching across formats are outside this prototype.

**Still unfinished:** measuring category accuracy, automated tests for the file actions, stronger isolation for the document reader, and stopping a scan partway through.

## Source material

- CEN 4010 Assignment 1 discovery record and Assignment 2 Solution Design Report.
- CEN 4010 Final Project brief and Grading Criteria.
- [v0.3.0 changelog](https://github.com/graciellalazzarino/AI_File_Organization/blob/v0.3.0/CHANGELOG.md), [test list](https://github.com/graciellalazzarino/AI_File_Organization/blob/v0.3.0/tests/README.md) and [code review](https://github.com/graciellalazzarino/AI_File_Organization/blob/v0.3.0/CODE_REVIEW.md).
