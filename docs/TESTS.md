# Test record

The app was called Annotation Pro Max until 28 December 2026.

How to run everything: `bash tools/test.sh` (server) and `node tools/e2e/phaseN.mjs` (a real Chrome window, driven by a script). Each run starts its own server with an empty data folder, so your projects are never touched.

## Phase 1: accounts, projects, library (27 December 2026)
- Server: 28 checks passed.
- Browser: 33 checks passed. They cover first start and recovery code, themes, people, a new project from a folder, repeated and unusable files, filtering, selecting, moving, dragging and searching, sharing out files, changing shortcuts, the 16 tool animations, sample projects, switching person, what an annotator may see, wrong password, phone width, and the automatic lock.

## Phase 2: image labelling, review, import and export (27 December 2026)
- Server: 33 checks passed. COCO files were also opened with COCO's own library (pycocotools), and every format was exported and read back.
- Browser: 45 checks passed. They cover every drawing tool, moving and resizing, undo, zoom, tags, comments on the image, saving when you leave quickly, the same file open in two windows, sending back and approving, two people labelling the same files, exporting, and importing into a new project.
- Faults found and fixed: double-click did not finish a line; named points were not saved; the review page overflowed with a long history; our own `about.txt` was mistaken for a label file.

## Phase 3: speech and whole clips (27 December 2026)
- Server: 14 checks passed. Tones at known times were read back from WAV, FLAC, MP3 and OGG files: sound, wave and labels agree to about a hundredth of a second. A 20 minute recording opens quickly.
- Browser: 35 checks passed. They cover marking, moving and fine-tuning segments, cutting and joining, Arabic and English transcripts, playing, looping, speed, zoom, markers, frequency boxes, comments at a moment, one-key labels for whole clips, and listening in review.
- Fixed after looking at the screens: labels spilled past the timeline when zoomed in; the player bar wrapped badly in narrow windows.

## Phase 4: voice health and other sounds (27 December 2026)
- Server: 13 checks passed. Pitch, loudness, jitter, shimmer and tone-to-noise were compared with Praat, the usual research tool, on six made-up voices and agree closely. Praat was used only as a reference and is not part of the app. Real patient recordings were not tested.
- Browser: 17 checks passed. They cover measurements that follow while you drag, 0 to 3 ratings, markers, the pitch range, extra rows, and drawing, resizing and moving frequency boxes.
- Fixed after looking at the screens: choosing a part scrolled the panel's title out of view; the pitch line was too dark in Snowy Cat.

## Phase 5: augmentation and versions (27 December 2026)
- Server: 30 checks passed. Coloured shapes were flipped, turned, slanted and zoomed, and the labels still fit them to within about 3 pixels. Sounds were slowed, sped up, shifted and raised, and their segments still fit to within 20 milliseconds. The same recipe always gives the same copies. A saved version stays the same after labels change or files are removed.
- Browser: 19 checks passed. They cover the live preview, the advice about left and right, dividing files, saving, exporting and deleting a version, and playing the examples.
- Fault found and fixed: the ready-made speed filter could move a sound by 46 milliseconds, so the app now has its own.

## Phase 6: smart tools (27 December 2026)
All three run on this computer. Nothing is sent anywhere.
- Server: 20 checks passed.
  - **Smart select:** one click on a circle, a star and a small square matched the true shape by more than 93%. Adding and taking away with more clicks works. The first look at a picture takes about 0.8 seconds, and each click after that takes well under a second, even on a 13-megapixel photo.
  - **Smart split:** every part was found, with its start and end within 0.06 seconds, in quiet and noisy recordings and on each side of a stereo call.
  - **Transcription:** two sentences spoken by the Windows voice came out word for word, and silence gave no made-up words.
  - **Models:** each download is compared with the published checksum. A changed file is thrown away, and a download can be stopped.
- Browser: 19 checks passed. The transcription answers were faked there, because the real model is tested on the server.
- Changed after testing: one click often picks a part, such as a cat's face, instead of the whole animal. The tool now offers **Smaller** and **Bigger** (`[` and `]`). The owl in the sample drawing can still need a second click with Shift.
- Not tested yet: Smart select on real photos, and transcription of Arabic or of real people. The small speech model is weaker at both accents and Arabic. The large one (3.1 GB) can be added under Smart tools.
- Transcription runs on the processor, at 2 to 3 seconds for a short sentence. The graphics card is not used, because an NVIDIA library (CUDA 12) is missing.

## Phase 7: AI suggestions and review (27 December 2026)
No paid service was called. Claude, OpenAI and Gemini were replaced by a stand-in that checks every request against each service's published format and answers from things it was taught. **Real requests to the three paid services are not tested yet, because that needs your own key.**
- Server: 55 checks passed. They cover keys (stored encrypted, never sent back to the page), who may send files, the cost estimate, suggesting, checking, comparing, stopping, unclear answers, busy services, and undoing.
- Browser: 39 checks passed, for images, recordings, a team with different roles, and phone width.
- **A real model on this computer** (`qwen3.5:9b` in Ollama, free, nothing sent away) was also tried on the four sample drawings:
  - Suggesting: 7 of 8 things found, with tight boxes. It missed the white cat in "garden 01.jpg".
  - Checking three images with one planted mistake each: with the final wording it found two, an owl called a cat and a box that was far too loose. It did not notice that the white cat had no label. An earlier wording did find the cat, but advised removing the loose box instead of fixing it.
  - This is a very small sample. Use "Label first, then compare" on your own files before you trust any model.
- Claude cannot listen to recordings. For voice it can only check what was written in transcripts.

## Phase 8: ready for a server (27 December 2026)
Nothing was put online.
- Server: 12 checks passed. They cover making, checking and restoring a backup, moving the work from one database to another and back, damaged backups, backups made while someone is saving, eight people saving the same file at once, six people adding the same folder at once, and signing in on a server.
- **Linux with PostgreSQL 18:** every server test also passed on Ubuntu with the database a server would use. Eight were skipped there: they need the Windows voice or a reference library.
- Browser: 10 checks passed in server mode, over HTTPS: the setup code, names hidden from strangers, two people working at once, and work done while the connection was down being saved when it came back.
- Fault found and fixed: two people adding the same folder at the same moment could have made its group twice.
- **Not tested yet:** building and starting the containers, and the real HTTPS certificate, because this computer has no Docker. The Compose file was only checked against its official format.

## Final check of everything (27 December 2026)
- All eight phases were run again on the finished app: 204 server checks and 217 browser checks passed. One server check only runs with PostgreSQL, where it passed too.
- Faults found and fixed: a screen reader did not hear the words on the voice "Try a sample project" button, and two error messages about AI connections would have failed to appear.

## Trying to break it (27 December 2026)
Nonsense in every field and address, damaged files, lost connections, wrong moves and random clicking.
- **Result:** 231 server checks and 292 browser checks passed on the finished app, with all earlier ones run again. Eight server checks were skipped because they need PostgreSQL, the Windows voice or a reference library.
- **Random use:** about 23,900 random clicks, keys and drags in ten runs, by an owner, a reviewer, an annotator and someone on a phone, all at once. In four of the runs one request in eight failed or was slow. Afterwards every file could still be opened, saved and exported.
- **Faults found and fixed, on the server:**
  - Very large numbers, broken characters and values such as "not a number" caused internal errors in about 25 places.
  - One bad line in a label file lost the whole file without a word, and one strange file blocked every later import. Now the rest is kept, and the bad line or file is named.
  - A half-copied picture made the whole upload fail on Windows.
  - More than 5,000 imported labels on one file could not be saved. The limit is now 20,000.
  - A damaged database, a missing disk, a wrong setting or a port in use ended the start with a page of code. Now it says what is wrong and what to do.
  - A damaged key file stopped AI connections. Now only the saved AI keys have to be entered again.
- **Faults found and fixed, on the pages:**
  - A fault in one page left the whole window blank. Now the page says so and offers **Try again**. On a slow connection the first page was blank too, and now says "Loading…".
  - Messages that came while a window was open were blurred behind it and could not be read.
  - A change made while signed out was lost, and **Done** could move on before a change was saved. Now the change is kept and sent later, and the file stays open until it is saved.
  - One unreadable file, or a dropped connection, lost the rest of an upload.
  - A failed export gave no reason. Missing pictures and recordings showed nothing, or stopped the page.
  - Wrong times were ignored without a word, and a double click could send something twice.
- **Run it again:** `bash tools/test.sh phase9`, `node tools/e2e/phase9.mjs`, and `node tools/e2e/random.mjs 7` (any number; the same number repeats the same choices, and `7 bad` adds a bad connection).
- **Not tested:** these changes with PostgreSQL (needed only for a server), real requests to Claude, OpenAI and Gemini, the containers, and your own files.

## Using Images with real photos (27 December 2026)
Seven ordinary pictures (a flower, a temple, landscapes and shapes) went through the whole of Images: load, label, review, augment and export.
- **Result:** all 19 checks along the way passed, and the exported COCO file held all five shapes with the right names and places. The damaged picture added on purpose was left out, with the reason.
- **Faults found and fixed:**
  - **Smart select** often marked a speck in the middle of an object instead of the object. When the model is unsure, the app now takes the largest outline with a clear edge. In 420 clicks on 15 objects it found the whole object 60% of the time, up from 51%, and small things such as the sun were still found every time. Strongly folded shapes still often give one fold: press **Bigger**.
  - Choosing a tiny label in the list jumped to 1200% zoom, and choosing a large one while zoomed in did not show all of it.
  - The empty Review page did not say that files count as done straight away when you work alone.

## Portable version (27 December 2026)

The exe was tested in a copy of the folder, with a bare Windows environment: no Python in the path, and wrong settings of another copy lying around. All 19 checks passed on the final build.

- It starts from a folder with Arabic letters and spaces in its name, only this computer can reach it, and it writes nothing outside `data`.
- Smart select, transcription and export work there. After moving and renaming the folder, the projects are still there. It takes another address when 4242 is in use.
- A second double-click shows the first window. Stop and the X button close the app and the database properly. If the window is killed, the app stops too and the work is kept.
- Clear messages: only the exe was copied, the folder is read-only, the database is damaged, the app stopped by itself.
- Every DLL that the program files ask for is in the folder or part of Windows. The build stops if one is missing.
- All browser tests ran on the portable copy: 294 checks passed. Random clicking: 4 checks passed. Server tests: 234 passed, 8 skipped (6 compare with Praat, 1 with pycocotools and 1 needs PostgreSQL; none of these is installed here).

Found and fixed on the way:

- **The app hung while starting from the exe.** It waited for a signal from the window in a way that stopped Windows from loading the maths libraries.
- **One copy reserved 1.7 GB of memory while doing nothing.** A maths library set memory aside for each of the 28 processor threads. It is now about 0.3 GB, in the normal version too.

Not tested: a second computer, a USB drive, Windows 10, and the warning that Windows shows for unsigned programs from a download.

## New name and first download (28 December 2026)

- **Everything again under the new name:** 236 server checks and 296 page checks passed. The page checks ran on the finished download itself. Projects, backups and exports from before the new name still open.
- **The download, used like a new visitor would:** unzipped, and every file marked as coming from the internet. All 19 checks of the exe passed. The first start took 4 to 6 seconds, and the next one 3 seconds.
- **The code, used like a new developer would:** a clean copy of only the published files builds, starts and passes its tests.
- **Fault found and fixed:** after a change of theme, the wave and the frequency picture kept the colours of the theme before. It showed while the video for the front page was being filmed.

Not tested: a second computer, a USB drive and Windows 10. The "Windows protected your PC" question does appear for a downloaded copy, and a person has to answer it.
