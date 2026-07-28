# Exam Classroom Object Detection (YOLO)

This is a small **object-detection** starter project that can help flag *potentially prohibited objects* during an exam (for example **cell phones**), using an Ultralytics YOLO model.

Important: This **does not “detect cheating”** with certainty. Use it only as an assistive tool, with clear notice/consent where required, and always keep a human in the loop.

## What it can detect (out of the box)

Using the default `yolov8n.pt` (COCO classes), you can flag objects like:

- `cell phone`
- `book`
- `laptop`

To detect your *specific* cheating items (cheat sheets, hidden notes, earbuds, etc.), you will usually need a **custom dataset + training**.

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Run (webcam)

```powershell
python .\cheat_watch.py --source 0 --suspicious "cell phone,book,laptop"
```

Press `q` to quit.

## Run (video file)

```powershell
python .\cheat_watch.py --source ".\my_exam_video.mp4" --save-video
```

## Output

- `outputs/events.csv` logs a row when a suspicious class is detected.
- `outputs/events/*.jpg` saves an annotated snapshot for each logged event.

## Notes / Tips

- If your classroom camera is far away, increase resolution and consider a larger model (e.g. `yolov8s.pt`) for accuracy (slower).
- Keep thresholds realistic: try `--conf 0.25` to catch more, or `--conf 0.5` to reduce false positives.
- Avoid making disciplinary decisions from automated output alone.

