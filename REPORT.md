# Project Report: Exam Monitoring with YOLOv8 (Object + Pose)

**Name:** _[Your name]_  
**Course / Class:** _[Your course]_  
**Instructor:** _[Instructor]_  
**Date:** _[YYYY-MM-DD]_  

## Abstract

This project implements a real-time computer-vision monitoring prototype for exam environments using Ultralytics YOLOv8 and OpenCV. Two complementary approaches are provided: (1) **object detection** to flag potentially prohibited items such as **cell phones**, **books**, and **laptops**, and (2) **pose estimation** to flag suspicious postures using simple **head-turn** and **body-tilt** heuristics. The system displays annotated video, logs events, and is designed to support human review rather than make automated disciplinary decisions.

## 1. Introduction

Maintaining fairness during examinations is difficult in large classrooms. Manual invigilation can miss brief events, and reviewing long videos is time-consuming. Computer vision can assist by highlighting moments that deserve attention (for example, a phone visible on a desk), while keeping a human in the loop for final judgment.

Important note: this system does **not** “detect cheating” with certainty. It only produces **signals** that may correlate with suspicious behavior and must be used with clear notice/consent and responsible data handling.

## 2. Objectives

- Capture live video from a webcam (or from a video file).
- Detect and highlight objects considered suspicious in an exam context (default: `cell phone`, `book`, `laptop`).
- Provide an alternative pose-based warning signal using head-turn + body-tilt heuristics.
- Annotate frames in real time with bounding boxes / keypoints and readable labels.
- Log suspicious events for later review (CSV + snapshots) for the object-detection mode.

## 3. Tools and Technologies

- **Language:** Python 3
- **Computer Vision:** OpenCV (`opencv-python`)
- **Deep Learning:** Ultralytics **YOLOv8** (`ultralytics`)
- **Numerical:** NumPy (`numpy`)

Repository files:

- `cheat_watch.py` — object detection exam monitor (suspicious item flagging + event logging)
- `pose_watch.py` — pose-based monitor (head-turn + body-tilt heuristics)
- `requirements.txt` — dependencies

## 4. System Overview (Pipeline)

The processing pipeline is similar for both scripts:

1. Open a video source (webcam index or video file).
2. Read frames in a loop.
3. Run YOLO inference on each frame.
4. Extract model outputs (boxes and/or keypoints).
5. Apply post-processing logic:
   - Object mode: flag detections whose class is in a “suspicious” list.
   - Pose mode: compute simple geometry-based heuristics from keypoints.
6. Draw overlays (boxes, labels, keypoints, FPS).
7. (Object mode) Save snapshots + append event rows to `outputs/events.csv`.

## 5. Methodology and Implementation

### 5.1 Object Detection Mode (`cheat_watch.py`)

**Goal:** flag presence of suspicious objects in the camera view.

Key implementation points:

- Loads a YOLO detection model (default `yolov8n.pt`).
- Maps class IDs to names using model metadata.
- Extracts detections as `(class_name, confidence, xyxy)` per frame.
- Compares each detection class name against a configurable suspicious list.
- Draws:
  - red boxes for suspicious classes
  - green boxes for other classes
- Logs events with a configurable cooldown:
  - CSV file: `outputs/events.csv`
  - Snapshot images: `outputs/events/*.jpg`

This design supports later review by pointing the user to specific timestamps/frames where suspicious items were present.

### 5.2 Pose Mode (`pose_watch.py`)

**Goal:** flag suspicious posture patterns using pose keypoints.

Key implementation points:

- Loads a YOLO pose model (default `yolov8n-pose.pt`).
- Extracts human bounding boxes and pose keypoints.
- Applies confidence gating for keypoints (`--min-kp-conf`).
- Uses two heuristics:

1) **Head-turn heuristic**
- Computes a normalized ratio: `eye_distance / shoulder_width` (falls back to bbox width).
- If the ratio is below `--head-ratio`, it flags a possible head turn.
- If only one eye is confidently detected, it also flags (often occurs in profile views).

2) **Body-tilt heuristic**
- Computes the angle of the line between shoulders relative to horizontal.
- If the angle exceeds `--tilt-deg`, it flags a possible tilt/lean.

To reduce flicker and false positives, the system introduces:

- `SUSPECT` label when a frame is suspicious
- `CHEATING` label only after `--hold-frames` consecutive suspicious frames

Additionally, a simple IoU-based tracker keeps stable IDs for people across frames (`--track-iou`).

## 6. How to Run

### 6.1 Install dependencies

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 6.2 Run object detection monitor (webcam)

```powershell
python .\cheat_watch.py --source 0 --suspicious "cell phone,book,laptop"
```

### 6.3 Run pose monitor (webcam)

```powershell
python .\pose_watch.py --source 0
```

Press `q` to quit in both scripts.

## 7. Parameters and Tuning

### 7.1 Object mode

- `--conf` higher reduces false positives (but may miss small objects).
- `--imgsz` larger improves accuracy but reduces FPS on CPU.
- `--event-cooldown` prevents repeated logs for the same object every frame.
- `--suspicious` must match the model’s class names (for `yolov8n.pt` these are COCO classes).

### 7.2 Pose mode

- `--min-kp-conf` increases stability (ignore low-confidence joints).
- `--head-ratio` smaller = stricter (fewer head-turn flags).
- `--tilt-deg` larger = stricter (fewer tilt flags).
- `--hold-frames` larger = less flicker, slower response.

Recommended starting point for CPU webcam:

- `--imgsz 640`
- `--hold-frames 3`

## 8. Results (Fill in)

_Add screenshots here (annotated frames) and record your measurements._

Example table format:

| Mode | Device | Avg FPS | Notes |
|------|--------|---------|------|
| Object (`cheat_watch.py`) | CPU | _[ ]_ | suspicious: phone/book/laptop |
| Pose (`pose_watch.py`) | CPU | _[ ]_ | head-turn + tilt heuristics |

## 9. Limitations

- **Not definitive**: the system cannot reliably determine intent or rule violations.
- **Camera angle and distance** strongly affect accuracy.
- **Occlusion** (hands/objects blocking view) reduces detection quality.
- **Pose heuristics are simplistic** and can misclassify normal movements.
- The default object model only detects COCO categories; custom items require **training**.

## 10. Ethical and Privacy Considerations

- Use only with **clear notice and consent** where required by policy/law.
- Store video/snapshots for the **minimum necessary time**.
- Restrict access to logs and snapshots; treat them as sensitive data.
- Always keep a **human reviewer** in the loop; avoid automated punishment decisions.

## 11. Future Improvements

- Train a custom model for the specific exam environment and prohibited items.
- Improve behavior signals with:
  - gaze estimation (with consent)
  - multi-person tracking (ByteTrack/DeepSORT)
  - temporal models to reduce false positives
- Add a simple GUI, alerting, and better report export (PDF/DOCX).

## 12. Conclusion

This project demonstrates a practical real-time monitoring prototype using YOLOv8. Object detection helps surface moments where prohibited items may be present, and pose-based signals offer an additional (but imperfect) behavioral cue. The system is best used as an assistive tool for human review, with careful attention to ethics, privacy, and responsible deployment.

