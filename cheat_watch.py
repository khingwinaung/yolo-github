from __future__ import annotations

import argparse
import csv
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable
import cv2
from ultralytics import YOLO



@dataclass(frozen=True)
class Detection:
    class_name: str
    confidence: float
    xyxy: tuple[int, int, int, int]


def _parse_suspicious(value: str) -> set[str]:
    items = [x.strip() for x in value.split(",") if x.strip()]
    return {x.lower() for x in items}


def _open_video_source(source: str) -> cv2.VideoCapture:
    if source.isdigit():
        return cv2.VideoCapture(int(source))
    return cv2.VideoCapture(source)


def _model_names(model: YOLO) -> dict[int, str]:
    names = getattr(model, "names", None)
    if isinstance(names, dict):
        return {int(k): str(v) for k, v in names.items()}
    if isinstance(names, (list, tuple)):
        return {i: str(v) for i, v in enumerate(names)}
    return {}


def _extract_detections(result, names: dict[int, str]) -> list[Detection]:
    boxes = getattr(result, "boxes", None)
    if boxes is None:
        return []

    xyxy = getattr(boxes, "xyxy", None)
    cls = getattr(boxes, "cls", None)
    conf = getattr(boxes, "conf", None)
    if xyxy is None or cls is None or conf is None:
        return []

    xyxy_np = xyxy.cpu().numpy() if hasattr(xyxy, "cpu") else xyxy
    cls_np = cls.cpu().numpy() if hasattr(cls, "cpu") else cls
    conf_np = conf.cpu().numpy() if hasattr(conf, "cpu") else conf

    detections: list[Detection] = []
    for i in range(len(conf_np)):
        class_id = int(cls_np[i])
        class_name = names.get(class_id, str(class_id))
        x1, y1, x2, y2 = (int(v) for v in xyxy_np[i])
        detections.append(
            Detection(
                class_name=class_name,
                confidence=float(conf_np[i]),
                xyxy=(x1, y1, x2, y2),
            )
        )
    return detections


def _draw_detections(
    frame: Any,
    detections: Iterable[Detection],
    suspicious: set[str],
) -> tuple[Any, list[Detection]]:
    annotated = frame.copy()
    suspicious_hits: list[Detection] = []
    for det in detections:
        is_suspicious = det.class_name.lower() in suspicious
        color = (0, 0, 255) if is_suspicious else (80, 200, 120)
        x1, y1, x2, y2 = det.xyxy
        cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)
        label = f"{det.class_name} {det.confidence:.2f}"
        cv2.putText(
            annotated,
            label,
            (x1, max(15, y1 - 6)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            color,
            2,
            cv2.LINE_AA,
        )
        if is_suspicious:
            suspicious_hits.append(det)
    return annotated, suspicious_hits


def _ensure_csv_header(path: Path, fieldnames: list[str]) -> None:
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()


def _append_csv(path: Path, fieldnames: list[str], row: dict[str, object]) -> None:
    with path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writerow(row)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Simple YOLO-based monitor that flags potentially prohibited objects "
            "(e.g., cell phones) during an exam. Use with consent and human review."
        )
    )
    parser.add_argument(
        "--source",
        default="0",
        help="Webcam index (e.g. 0) or path to a video file.",
    )
    parser.add_argument(
        "--model",
        default="yolov8n.pt",
        help="Ultralytics model weights path/name (e.g. yolov8n.pt).",
    )
    parser.add_argument(
        "--suspicious",
        default="cell phone,book,laptop",
        help="Comma-separated class names to flag (must match the model's class names).",
    )
    parser.add_argument("--conf", type=float, default=0.35, help="Confidence threshold.")
    parser.add_argument("--iou", type=float, default=0.5, help="IoU threshold.")
    parser.add_argument("--imgsz", type=int, default=640, help="Inference image size.")
    parser.add_argument(
        "--device",
        default="",
        help="Ultralytics device string (e.g. 'cpu', '0'). Leave empty for auto.",
    )
    parser.add_argument(
        "--event-cooldown",
        type=float,
        default=2.0,
        help="Seconds between logged events per class.",
    )
    parser.add_argument(
        "--out-dir",
        default="outputs",
        help="Directory to write logs and snapshots.",
    )
    parser.add_argument(
        "--save-video",
        action="store_true",
        help="Save annotated output video to out-dir.",
    )
    parser.add_argument(
        "--no-display",
        action="store_true",
        help="Do not open a live window (useful for headless runs).",
    )
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    events_dir = out_dir / "events"
    events_dir.mkdir(parents=True, exist_ok=True)

    model = YOLO(args.model)
    names = _model_names(model)

    suspicious = _parse_suspicious(args.suspicious)
    if not suspicious:
        raise SystemExit("--suspicious must contain at least one class name")

    cap = _open_video_source(args.source)
    if not cap.isOpened():
        raise SystemExit(f"Could not open source: {args.source}")

    fps = cap.get(cv2.CAP_PROP_FPS)
    if not fps or fps <= 0:
        fps = 30.0

    writer = None
    out_video = None
    fourcc = None
    if args.save_video:
        out_video = out_dir / f"annotated_{datetime.now().strftime('%Y%m%d_%H%M%S')}.mp4"
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")

    csv_path = out_dir / "events.csv"
    fieldnames = [
        "timestamp_local",
        "source",
        "class_name",
        "confidence",
        "x1",
        "y1",
        "x2",
        "y2",
        "frame_index",
        "video_time_ms",
        "snapshot_path",
    ]
    _ensure_csv_header(csv_path, fieldnames)

    last_event_by_class: dict[str, float] = {}
    frame_index = 0

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break

            frame_index += 1
            results = model.predict(
                source=frame,
                conf=args.conf,
                iou=args.iou,
                imgsz=args.imgsz,
                device=args.device if args.device else None,
                verbose=False,
            )
            result = results[0] if results else None
            detections = _extract_detections(result, names) if result is not None else []
            annotated, suspicious_hits = _draw_detections(frame, detections, suspicious)

            now = time.time()
            snapshot_path = ""
            video_time_ms = float(cap.get(cv2.CAP_PROP_POS_MSEC) or 0.0)

            for det in suspicious_hits:
                key = det.class_name.lower()
                last_time = last_event_by_class.get(key, 0.0)
                if now - last_time < float(args.event_cooldown):
                    continue

                if not snapshot_path:
                    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
                    snapshot_path = str(events_dir / f"{stamp}.jpg")
                    cv2.imwrite(snapshot_path, annotated)

                x1, y1, x2, y2 = det.xyxy
                row = {
                    "timestamp_local": datetime.now().isoformat(timespec="seconds"),
                    "source": args.source,
                    "class_name": det.class_name,
                    "confidence": f"{det.confidence:.4f}",
                    "x1": x1,
                    "y1": y1,
                    "x2": x2,
                    "y2": y2,
                    "frame_index": frame_index,
                    "video_time_ms": f"{video_time_ms:.2f}",
                    "snapshot_path": snapshot_path,
                }
                _append_csv(csv_path, fieldnames, row)
                last_event_by_class[key] = now

            overlay = f"Suspicious: {len(suspicious_hits)}  (q to quit)"
            cv2.putText(
                annotated,
                overlay,
                (10, 24),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (255, 255, 255),
                2,
                cv2.LINE_AA,
            )

            if args.save_video and writer is None:
                h, w = annotated.shape[:2]
                writer = cv2.VideoWriter(str(out_video), fourcc, fps, (w, h))
                if not writer.isOpened():
                    raise SystemExit(f"Could not open video writer: {out_video}")

            if writer is not None:
                writer.write(annotated)

            if not args.no_display:
                cv2.imshow("Exam Monitor (Object Detection)", annotated)
                if (cv2.waitKey(1) & 0xFF) == ord("q"):
                    break

    finally:
        cap.release()
        if writer is not None:
            writer.release()
        if not args.no_display:
            cv2.destroyAllWindows()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
