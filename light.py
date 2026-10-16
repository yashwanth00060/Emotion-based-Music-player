import cv2

video_capture = None


def start_camera():
    global video_capture
    if video_capture is not None and video_capture.isOpened():
        return True
    video_capture = cv2.VideoCapture(0)
    if not video_capture.isOpened():
        video_capture.release()
        video_capture = None
        return False
    return True


def stop_camera():
    global video_capture
    if video_capture is not None:
        video_capture.release()
        video_capture = None


def camera_is_on():
    return video_capture is not None and video_capture.isOpened()


def nolight():
    if not camera_is_on():
        return False, None
    return video_capture.read()