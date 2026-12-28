<p align="center">
  <img src="assets/hero.webp" width="100%" alt="Earmark Annotate. Label what you see. Label what you hear. Two windows of the app: an image with two cats, an owl and the moon labelled, and a recording with its speakers and words.">
</p>

<h1 align="center">Earmark Annotate</h1>

<p align="center">
  A free app for labelling images and voice recordings, to train and test models.<br>
  It runs on your own computer, with nothing to install, no online account and no ads.
</p>

<p align="center">
  <a href="https://github.com/CS42org/earmark-annotate/releases/latest/download/Earmark-Annotate-Windows.zip"><img src="assets/button-download.webp" height="60" alt="Download for Windows"></a>
  <a href="assets/earmark-annotate.mp4"><img src="assets/button-video.webp" height="60" alt="Watch the video"></a>
</p>

<p align="center">
  For Windows 10 and 11, 64-bit. 814 MB download, 1.2 GB unzipped.<br>
  <a href="https://github.com/CS42org/earmark-annotate/releases">All versions</a>&nbsp;&nbsp;·&nbsp;
  <a href="#opening-it-for-the-first-time">First time?</a>&nbsp;&nbsp;·&nbsp;
  <a href="docs/DEVELOP.md">Work on the code</a>&nbsp;&nbsp;·&nbsp;
  <a href="https://github.com/CS42org/earmark-annotate/issues">Report a problem</a>
</p>

<br>

<p align="center">
  <a href="assets/earmark-annotate.mp4"><img src="assets/preview.webp" width="100%" alt="A short silent film of the app: one click outlines a cat, a box is drawn around the moon, copies are made with their labels, and a recording is split, given speakers and written down."></a><br>
  <sub>Parts of the video. The whole one takes 83 seconds, has captions and no sound.</sub>
</p>

<br>

<h2 align="center">Images</h2>

<p align="center">
  <img src="assets/images.webp" width="100%" alt="One click finds the outline. 1: Every tool has one key. Point at it, and a short animation shows what it does. 2: Smart select outlined the whole cat from one click. 3: Labels have number keys, so your hand stays on the keyboard. 4: Ctrl Enter marks it done and opens the next image.">
</p>

<details>
<summary><b>The image tools</b></summary>
<br>

| Tool | Key | What it is for |
|---|---|---|
| Select | V | Move or resize a shape |
| Box | B | Drag from one corner to the other |
| Polygon | P | Click around the object |
| Brush | M | Paint over the object, then trim with the eraser |
| Smart select | S | Click an object, and the outline finds its edge |
| Keypoints | K | Place joints one by one, with lines between them |
| Line | L | Follow an edge, such as a road |
| Tags | C | Label the whole image |

Opens JPG, PNG, WebP, TIFF and BMP, in folders or a ZIP. All keys can be changed.

</details>

<br>

<h2 align="center">Voice</h2>

<p align="center">
  <img src="assets/voice.webp" width="100%" alt="Who spoke, when, and what they said. 1: Smart split finds the parts between the silences. 2: The frequency picture shows where a word really starts. 3: The app writes the words down, on your computer. You check them. 4: One row says who spoke, the next what was said.">
</p>

<p align="center">
  <img src="assets/health.webp" width="100%" alt="Voice health. See the voice, not only hear it. 1: Pitch and loudness run under the wave. 2: Measurements follow the part you mark. They are not a diagnosis. 3: Rate how it sounds, from 0 to 3.">
</p>

<details>
<summary><b>The four kinds of voice project</b></summary>
<br>

| Kind | What you mark |
|---|---|
| Speech | Who spoke, when, and what they said |
| Voice health | Breathing, vowels and coughs, with pitch, loudness, jitter, shimmer and tone to noise |
| Commands or emotion | One label for each whole clip |
| Other sounds | Animals, machines, music and events, with boxes around single frequencies |

Opens WAV, MP3, FLAC, M4A and OGG, in folders or a ZIP. The measurements are for research. Earmark Annotate is not a medical device.

</details>

<br>

<h2 align="center">From labels to a data set</h2>

<p align="center">
  <img src="assets/augment.webp" width="100%" alt="Augment. More training data, labels still in place. 1: Switch on the changes you want: flip, rotate, blur, noise and more. 2: Every copy keeps its labels, moved to match. 3: A warning appears when a change would make a label wrong.">
</p>

<p align="center">
  <img src="assets/review.webp" width="100%" alt="Teams. A second pair of eyes. 1: Finished files wait here for a check. 2: Comments are pinned to the exact spot on the image. 3: Press A to approve, or X to send it back.">
</p>

<p align="center">
  <img src="assets/export.webp" width="100%" alt="Export. Ready for your model. 1: COCO, YOLO, Pascal VOC, masks, CSV, or everything in one file. 2: The app says what a format cannot hold. 3: It can divide the files into training, validation and test.">
</p>

<details>
<summary><b>All formats</b></summary>
<br>

| For | Formats |
|---|---|
| Images | COCO, YOLO boxes, YOLO outlines, Pascal VOC, PNG masks, CSV, and JSON with everything |
| Voice | Audacity, Praat TextGrid, RTTM, SRT, WebVTT, CSV, and JSON with everything |

Labels in these formats can be loaded too, apart from PNG masks.

</details>

<details>
<summary><b>AI help, with your own key</b></summary>
<br>

Smart select, Smart split and transcription run on your computer and need no key. If you like, you can also connect Claude, OpenAI or Gemini with your own key, or a free model on your computer through Ollama. It can suggest labels, or check the ones you made. You see the likely cost before anything is sent, and you decide which suggestions to keep.

Our tests used a stand-in for the three paid services, and a real model in Ollama. Real requests to Claude, OpenAI and Gemini have not been tested yet.

</details>

<br>

<h2 align="center">Six looks</h2>

<p align="center">
  <img src="assets/themes.webp" width="100%" alt="Six looks, one menu: Orange Cat, Snowy Cat, Night Owl, Midnight, Forest Owl and Dusk Owl.">
</p>

<br>

## Opening it for the first time

<img src="assets/window.webp" width="380" align="right" alt="The small window of the app. It says that the app is running, with the buttons Open the app and Stop.">

1. **[Download the ZIP](https://github.com/CS42org/earmark-annotate/releases/latest/download/Earmark-Annotate-Windows.zip)** and choose **Extract all**. A short place such as `C:\` or `D:\` works best, because Windows has trouble with very long folder names.
2. **Double-click `Earmark Annotate.exe`** in the new folder. The app opens in your web browser. Keep the small window open while you work, and press **Stop** when you are done.
3. **If Windows shows "Windows protected your PC"**, choose **More info**, then **Run anyway**. It appears because the app isn't code-signed yet. A PC with Smart App Control switched on blocks all such apps.
4. **Try a sample project** on the first page to see how everything works.

Only download the app from this page. To check the file, compare its SHA-256 code with the one on the [releases page](https://github.com/CS42org/earmark-annotate/releases):

```powershell
Get-FileHash .\Earmark-Annotate-Windows.zip
```

## Your files stay with you

- Everything you load and label is in the `data` folder beside the app. Copy that folder to make a backup, or the whole folder to move to another computer.
- The app works without the internet, and other computers cannot reach it. Nothing is sent to us, and there is no tracking.
- Only the AI help above sends files anywhere: to the service you connect, when you ask it to.
- Several people can use the app on one computer, each with a name and password. To work at the same time from different places, [put it on a server](docs/VPS.md).

## Good to know

- The app is in English. Transcripts can be in any language, but the included speech model is small and makes more mistakes outside English.
- It was tested on Windows 11. Windows 10 should work and has not been tested yet. [What was tested](docs/TESTS.md) has the details.
- To update, press **Stop**, unzip the new version to another place, and move your `data` folder into it.

## Problems and ideas

[Open an issue](https://github.com/CS42org/earmark-annotate/issues) or write to [hello@cs42.org](mailto:hello@cs42.org).

## License

The code is under the [MIT License](LICENSE). The download also holds the work of others, such as Python, FFmpeg, SAM 2.1 and Whisper, each under its own licence. `Licences.txt` in the folder lists them. Because two of the video parts of FFmpeg are under the GPL, the download as a whole is offered under the GPL, version 3.

<br>

<p align="center">
  <a href="https://cs42.org"><img src="assets/cs42-badge.png" width="44" height="44" alt="CS42"></a><br>
  More free apps and games on <a href="https://cs42.org">cs42.org</a>&nbsp;&nbsp;·&nbsp; <a href="https://www.instagram.com/cs42_org/">Instagram</a>
</p>
