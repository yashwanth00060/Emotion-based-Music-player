#!/usr/bin/env python3
    # -*- coding: utf-8 -*-

import cv2
import argparse
import atexit
import errno
import json
import mimetypes
import time
import os
import Update_Model
import glob
import random
import eel
import light
import numpy as np
from bottle import default_app, request, response, static_file
from local_store import LocalStore
#import winsound

frequency=2500
duration=1000

eel.init('WD')
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("DATA_DIR", os.path.join(BASE_DIR, "data"))
CAMERA_MODE = os.environ.get("CAMERA_MODE", "opencv").lower()
store = LocalStore(
    os.path.join(DATA_DIR, "music_player.sqlite3"),
    os.path.join(DATA_DIR, "music"),
)
emotions=["angry", "happy", "sad", "neutral"]
fishface = cv2.face.FisherFaceRecognizer_create()
font = cv2.FONT_HERSHEY_SIMPLEX
'''try:
    fishface.load("model.xml")
except:
    print("No trained model found... --update will create one.")'''

parser=argparse.ArgumentParser(description="Options for emotions based music player(Updating the model)")
parser.add_argument("--update", help="Call for taking new images and retraining the model.", action="store_true")
parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")), help="Port for the local Eel interface.")
parser.add_argument("--host", default=os.environ.get("HOST", "localhost"), help="Interface to bind (use 0.0.0.0 for hosting).")
args=parser.parse_args()    
facedict={}
facecascade=cv2.CascadeClassifier("haarcascade_frontalface_default.xml")
atexit.register(light.stop_camera)

def crop(clahe_image, face):
    for (x, y, w, h) in face:
        faceslice=clahe_image[y:y+h, x:x+w]
        faceslice=cv2.resize(faceslice, (350, 350))
        facedict["face%s" %(len(facedict)+1)]=faceslice
    return faceslice

def grab_face():
    ret, frame=light.nolight()
    if not ret or frame is None:
        return None
    gray=cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    clahe=cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8,8))
    clahe_image=clahe.apply(gray)
    return clahe_image

def detect_face():
    clahe_image=grab_face()
    if clahe_image is None:
        return None
    face=facecascade.detectMultiScale(clahe_image, scaleFactor=1.1, minNeighbors=5, minSize=(30, 30), flags=cv2.CASCADE_SCALE_IMAGE)
    if len(face)>=1:
        crop(clahe_image, face)
        return True
    else:
        return False

def save_face(emotion):
    print("\n\nLook "+emotion+" untill the timer expires and keep the same emotion for some time.")
    #winsound.Beep(frequency, duration)
    print('\a')
    
    
    for i in range(0, 5):
        print(5-i)
        time.sleep(1)
    
    while len(facedict.keys())<16:
        detect_face()

    for i in facedict.keys():
        path, dirs, files = next(os.walk("dataset/%s" %emotion))
        file_count = len(files)+1
        cv2.imwrite("dataset/%s/%s.jpg" %(emotion, (file_count)), facedict[i])
    facedict.clear()

def update_model(emotions):
    print("Update mode for model is ready")
    checkForFolders(emotions)
    
    for i in range(0, len(emotions)):
        save_face(emotions[i])
    print("Collected the images, looking nice! Now updating the model...")
    Update_Model.update(emotions)
    print("Model train successful!!")

def checkForFolders(emotions):
    for emotion in emotions:
        if os.path.exists("dataset/%s" %emotion):
            pass
        else:
            os.makedirs("dataset/%s" %emotion)

def identify_emotions():
    prediction=[]
    confidence=[]

    for i in facedict.keys():
        pred, conf=fishface.predict(facedict[i])
        prediction.append(pred)
        confidence.append(conf)
    if not prediction:
        facedict.clear()
        raise RuntimeError("No face was detected. Face the camera and try again.")
    output=emotions[max(set(prediction), key=prediction.count)]    
    print("You seem to be %s" %output) 
    facedict.clear()
    return output;
    #songlist=[]
    #songlist=sorted(glob.glob("songs/%s/*" %output))
    #random.shuffle(songlist)
    #os.startfile(songlist[0])
@eel.expose
def register_account(username, password):
    return store.register(username, password)


@eel.expose
def login_account(username, password):
    return store.login(username, password)


@eel.expose
def logout_account(token):
    account = store.current_user(token)
    result = store.logout(token)
    if account is not None:
        light.stop_camera()
    return result


@eel.expose
def current_account(token):
    account = store.current_user(token)
    if account is None:
        return {"error": "Please sign in to continue."}
    return account


@eel.expose
def get_playlist(token):
    return store.playlist(token)


@eel.expose
def remove_song(token, song_id):
    return store.remove_song(token, song_id)


@eel.expose
def set_song_emotion(token, song_id, emotion):
    return store.set_song_emotion(token, song_id, emotion)


@eel.expose
def get_song_ticket(token, song_id):
    return store.media_ticket(token, song_id)


@eel.expose
def camera_status(token):
    if store.current_user(token) is None:
        return {"error": "Please sign in to continue."}
    return {"enabled": light.camera_is_on()}


@eel.expose
def set_camera_enabled(token, enabled):
    if store.current_user(token) is None:
        return {"error": "Please sign in to continue."}
    if CAMERA_MODE == "browser":
        return {"enabled": bool(enabled)}
    if enabled:
        if not light.start_camera():
            return {"error": "The webcam could not be opened. Check camera permissions and try again."}
        return {"enabled": True}
    light.stop_camera()
    return {"enabled": False}


@eel.expose
def get_camera_mode(token):
    if store.current_user(token) is None:
        return {"error": "Please sign in to continue."}
    return {"mode": CAMERA_MODE}


@default_app().get("/media/<song_id>")
def serve_song(song_id):
    ticket = request.query.get("ticket", "")
    audio_path = store.media_path(ticket, song_id)
    if audio_path is None:
        return static_file("not-found", root=BASE_DIR, status=404)
    content_type = mimetypes.guess_type(audio_path.name)[0] or "application/octet-stream"
    return static_file(audio_path.name, root=str(store.music_path), mimetype=content_type)


@default_app().post("/api/analyze")
def analyze_browser_frame():
    response.content_type = "application/json"
    token = request.get_header("X-Session-Token", "")
    if store.current_user(token) is None:
        response.status = 401
        return json.dumps({"error": "Your session has expired. Sign in again."})
    if CAMERA_MODE != "browser":
        response.status = 404
        return json.dumps({"error": "Browser camera analysis is not enabled."})
    upload = request.files.get("frame")
    if upload is None:
        response.status = 400
        return json.dumps({"error": "No camera frame was received."})
    frame_bytes = upload.file.read(5 * 1024 * 1024 + 1)
    if len(frame_bytes) > 5 * 1024 * 1024:
        response.status = 413
        return json.dumps({"error": "The camera frame is too large."})
    if not frame_bytes.startswith(b"\xff\xd8"):
        response.status = 400
        return json.dumps({"error": "The camera frame was not a valid JPEG image."})
    image = cv2.imdecode(
        np.frombuffer(frame_bytes, dtype="uint8"),
        cv2.IMREAD_COLOR,
    )
    if image is None:
        response.status = 400
        return json.dumps({"error": "The camera frame could not be decoded."})
    model_path = os.path.join(BASE_DIR, "model2.xml")
    if not os.path.isfile(model_path):
        response.status = 503
        return json.dumps({"error": "The emotion model is missing. Add a trained model2.xml file first."})
    try:
        fishface.read(model_path)
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        clahe_image = cv2.createCLAHE(
            clipLimit=2.0, tileGridSize=(8, 8)
        ).apply(gray)
        faces = facecascade.detectMultiScale(
            clahe_image,
            scaleFactor=1.1,
            minNeighbors=5,
            minSize=(30, 30),
            flags=cv2.CASCADE_SCALE_IMAGE,
        )
        if len(faces) == 0:
            return json.dumps({"error": "No face was detected. Face the camera and try again."})
        predictions = []
        for (x, y, width, height) in faces:
            face = cv2.resize(
                clahe_image[y : y + height, x : x + width], (350, 350)
            )
            prediction, _confidence = fishface.predict(face)
            predictions.append(emotions[prediction])
        return json.dumps(
            {"emotion": max(set(predictions), key=predictions.count)}
        )
    except cv2.error:
        response.status = 500
        return json.dumps({"error": "Could not analyze the camera frame with the emotion model."})


@default_app().post("/upload-song")
def upload_song():
    response.content_type = "application/json"
    token = request.get_header("X-Session-Token", "")
    emotion = request.forms.get("emotion", "")
    upload = request.files.get("audio")
    if upload is None:
        response.status = 400
        return json.dumps({"error": "Choose an audio file to add."})
    result = store.add_song(token, upload.filename, emotion, upload.file)
    if "error" in result:
        response.status = 401 if "session has expired" in result["error"] else 400
    return json.dumps(result)


@eel.expose
def getEmotion(token):
    facedict.clear()
    if store.current_user(token) is None:
        return {"error": "Please sign in to continue."}
    if CAMERA_MODE == "browser":
        return {"error": "Use the camera control in the browser to analyze your expression."}
    if not light.camera_is_on():
        return {"error": "Turn the camera on before analyzing your expression."}
    if args.update:
        update_model(emotions)
        return {"status": "Model updated"}

    model_path = os.path.join(BASE_DIR, "model2.xml")
    if not os.path.isfile(model_path):
        return {"error": "The emotion model is missing. Add a trained model2.xml file first."}
    fishface.read(model_path)
    camera_available=False
    for _ in range(10):
        camera_available = detect_face() is not None or camera_available
    if not camera_available:
        facedict.clear()
        return {"error": "Unable to read from the webcam. Check camera access and try again."}
    try:
        return {"emotion": identify_emotions()}
    except RuntimeError as error:
        return {"error": str(error)}

try:
    eel.start(
        'main.html',
        port=args.port,
        host=args.host,
        mode=False if args.host != "localhost" else "chrome",
    )
except OSError as error:
    if error.errno != errno.EADDRINUSE or args.port != 8000 or args.host != "localhost":
        raise
    print("Port 8000 is already in use; starting on port 8001 instead.")
    eel.start('main.html', port=8001, host="localhost", mode="chrome")
    
