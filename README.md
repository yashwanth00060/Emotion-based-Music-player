# Emotion-Based Music Player

## Introduction

The Emotion-Based Music Player is a Python project that utilizes facial recognition to detect emotions and play music accordingly. It combines computer vision techniques, emotion recognition, and a simple graphical user interface created with Eel to provide an interactive music experience.

## Features

1. **Local accounts:** Register and sign in to a local account. Passwords are stored as salted PBKDF2 hashes.
2. **Emotion playlists:** Add MP3, WAV, OGG, M4A, and FLAC tracks to separate angry, happy, sad, and neutral categories; play or remove tracks from your account's playlist.
3. **Camera privacy control:** The webcam starts off and can be switched on or off in the app.
4. **Emotion detection:** Recognizes angry, happy, sad, and neutral expressions when the camera is on.
5. **Local storage:** Accounts, sessions, playlists, and imported audio remain in the local `data/` directory.

## Project Structure

- **WD Folder:** Contains web-related files for the Eel GUI.
  - `main.html`: The main HTML file for the GUI.
  - `header.css`, `background.css`, `player.css`: CSS files for styling.
  - `code.js`: JavaScript file for handling GUI interactions.
  - `eel.js`: Eel library file.

- **Images Folder:** Contains images used in the GUI.

- **Capture.py:** The main script for capturing facial expressions and updating the dataset.

- **Update_Model.py:** Script for updating the emotion detection model.

- **Light.py:** Module for controlling the lighting conditions during face capture.

- **Haarcascade_frontalface_default.xml:** Haarcascade XML file for face detection.

## System Requirements

- Python 3.x
- OpenCV
- Eel
- Other dependencies (see `requirements.txt`)

## Installation (IMPORTANT)

 Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

## Usage
### Note: Make sure you have a camera connected to your computer or ensure it is turned on before running the code.

1. Navigate to the project directory:

   ```bash
   cd emotion-based-music-player
   ```

2. Run the main script:

   ```bash
   python capture.py
   ```

   The local interface uses port 8000 by default and falls back to port 8001 if 8000 is busy. To choose a port explicitly, use `python capture.py --port 8001`.

3. The GUI will open, and the system will start capturing facial expressions.

4. Create a local account or sign in.
5. Add audio tracks to your playlist. Imported tracks are copied into local app storage.
6. Turn on the camera when you want to analyze an expression, then turn it off when finished.

## Local data and privacy

Account and playlist data are stored in `data/music_player.sqlite3`; uploaded music is stored in `data/music/`. This data is excluded from Git by `.gitignore`. Passwords are never stored in plaintext. Camera access is off until enabled in the interface, and is released when switched off or when signing out. The app binds its local interface to `localhost`; it is intended for use on the same machine, not as a public or multi-device service. Back up or remove `data/` to manage locally stored accounts and music.

Audio uploads are streamed to local disk in bounded chunks rather than loaded as a whole song into application memory. There is no app-imposed file-size limit; practical limits are available disk space and the local operating system. Supported file types are checked before a track is added.

Choose an emotion when adding tracks, or change a track's category from its playlist row. Existing tracks from earlier versions are kept and placed in the neutral category by default; you can move them using the row's category selector.

## Deploy to Render

The included `render.yaml` configures a paid Render web service with a persistent disk at `/var/data`. The deployment uses the browser camera: the webcam remains off until the user enables it, and only the still frame submitted for emotion analysis is sent to the service. Frames are processed in memory and are not added to the song library.

1. Push this project to a private or public GitHub repository.
2. In Render, choose **New → Blueprint**, connect the repository, and apply the `render.yaml` Blueprint.
3. Confirm the `starter` web-service plan and persistent disk before creating the service; the disk is required to retain accounts and playlists across redeploys.
4. Wait for the deploy to become healthy, then open the HTTPS URL, register an account, and allow camera access when prompted.

The web service requires `model2.xml` to be included in the repository. The disk retains the SQLite account database and audio files under `/var/data`. The hosted page uses HTTPS so browsers can grant camera access. Emotion recognition still runs on the Python host after the browser sends an image; this is a local-device deployment feature and is **not** a substitute for a privacy/security review before public use. Render may impose request, connection, or disk limits beyond the application's own upload logic.

## Options

- **Hard Update (Optional):**
If you have a predefined dataset, use hard_update.py to perform a hard update of the emotion recognition model.

  ```bash
  python hard_update.py
  ```

## Troubleshooting

- **AttributeError: module 'cv2' has no attribute 'face':**
  If you encounter this error, ensure that the required OpenCV modules are installed:

  ```bash
  pip install opencv-python opencv-contrib-python
  ```
