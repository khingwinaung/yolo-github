from __future__ import annotations

import argparse
import math
import time
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np
from ultralytics import YOLO

KP_NOSE = 0
KP_LEFT_EYE = 1
KP_RIGHT_EYE = 2
KP_LEFT_EAR = 3
KP_RIGHT_EAR = 4
KP_LEFT_SHOULDER = 5
KP_RIGHT_SHOULDER = 6


@dataclass
class PoseDetection:
    xyxy: tuple[int, int, int, int]
    keypoints_xy: np.ndarray  # (K, 2)
    keypoints_conf: np.ndarray | None  # (K,)


@dataclass
class Track:
    track_id: int
    xyxy: tuple[int, int, int, int]
    cheat_streak: int = 0
    last_seen_ts: float = 0.0


def _open_video_source(source: str) -> cv2.VideoCapture:
    if source.isdigit():
        return cv2.VideoCapture(int(source))
    return cv2.VideoCapture(source)


def _to_numpy(value: Any) -> np.ndarray:
    if hasattr(value, "cpu"):
        value = value.cpu()
    if hasattr(value, "numpy"):
        return value.numpy()
    return np.asarray(value)


def _kp_point(
    keypoints_xy: np.ndarray,
    keypoints_conf: np.ndarray | None,
    index: int,
    min_conf: float,
) -> tuple[float, float] | None:
    x = float(keypoints_xy[index][0])
    y = float(keypoints_xy[index][1])
    if x <= 0 or y <= 0:
        return None
    if keypoints_conf is not None:
        conf = float(keypoints_conf[index])
        if conf < min_conf:
            return None
    return (x, y)


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _iou_xyxy(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b

    inter_x1 = max(ax1, bx1)
    inter_y1 = max(ay1, by1)
    inter_x2 = min(ax2, bx2)
    inter_y2 = min(ay2, by2)

    inter_w = max(0, inter_x2 - inter_x1)
    inter_h = max(0, inter_y2 - inter_y1)
    inter_area = inter_w * inter_h

    area_a = max(0, ax2 - ax1) * max(0, ay2 - ay1)
    area_b = max(0, bx2 - bx1) * max(0, by2 - by1)
    denom = float(area_a + area_b - inter_area)
    if denom <= 0:
        return 0.0
    return float(inter_area) / denom


def _extract_pose_detections(result: Any) -> list[PoseDetection]:
    keypoints = getattr(result, "keypoints", None)
    boxes = getattr(result, "boxes", None)
    if keypoints is None or boxes is None:
        return []

    xy = getattr(keypoints, "xy", None)
    if xy is None:
        return []

    xy_np = _to_numpy(xy)
    conf = getattr(keypoints, "conf", None)
    conf_np = _to_numpy(conf) if conf is not None else None
    if conf_np is not None and conf_np.ndim == 3 and conf_np.shape[-1] == 1:
        conf_np = conf_np[..., 0]

    boxes_xyxy = getattr(boxes, "xyxy", None)
    if boxes_xyxy is None:
        return []
    boxes_np = _to_numpy(boxes_xyxy)

    count = min(len(xy_np), len(boxes_np))
    detections: list[PoseDetection] = []
    for i in range(count):
        x1, y1, x2, y2 = (int(v) for v in boxes_np[i])
        detections.append(
            PoseDetection(
                xyxy=(x1, y1, x2, y2),
                keypoints_xy=xy_np[i],
                keypoints_conf=conf_np[i] if conf_np is not None else None,
            )
        )
    return detections


def _analyze_pose(
    det: PoseDetection,
    *,
    min_kp_conf: float,
    head_ratio_thresh: float,
    tilt_deg_thresh: float,
) -> tuple[bool, list[str]]:
    kp_xy = det.keypoints_xy
    kp_conf = det.keypoints_conf

    left_eye = _kp_point(kp_xy, kp_conf, KP_LEFT_EYE, min_kp_conf)
    right_eye = _kp_point(kp_xy, kp_conf, KP_RIGHT_EYE, min_kp_conf)
    left_shoulder = _kp_point(kp_xy, kp_conf, KP_LEFT_SHOULDER, min_kp_conf)
    right_shoulder = _kp_point(kp_xy, kp_conf, KP_RIGHT_SHOULDER, min_kp_conf)

    x1, y1, x2, y2 = det.xyxy
    bbox_w = max(1.0, float(x2 - x1))

    reasons: list[str] = []

    # --- Head turn heuristic ---
    # Normalize eye distance by shoulder width (fallback to bbox width).
    scale = bbox_w
    if left_shoulder is not None and right_shoulder is not None:
        shoulder_w = _dist(left_shoulder, right_shoulder)
        if shoulder_w > 1:
            scale = shoulder_w

    if left_eye is not None and right_eye is not None:
        eye_w = _dist(left_eye, right_eye)
        ratio = eye_w / scale
        if ratio < head_ratio_thresh:
            reasons.append(f"head_turn eye/scale={ratio:.2f}")
    elif (left_eye is None) != (right_eye is None):
        # Only one eye confidently detected (often happens in profile/head turn).
        reasons.append("head_turn one_eye")

    # --- Body tilt heuristic ---
    if left_shoulder is not None and right_shoulder is not None:
        dx = left_shoulder[0] - right_shoulder[0]
        dy = left_shoulder[1] - right_shoulder[1]
        angle = abs(math.degrees(math.atan2(dy, dx)))
        # Convert to 0..90 degrees relative to horizontal.
        angle = min(angle, 180.0 - angle)
        if angle > tilt_deg_thresh:
            reasons.append(f"tilt {angle:.0f}deg")

    return (len(reasons) > 0), reasons


def _assign_tracks(
    tracks: list[Track],
    detections: list[PoseDetection],
    *,
    track_iou_thresh: float,
    now_ts: float,
) -> list[tuple[Track, PoseDetection]]:
    if not detections:
        return []

    unmatched_tracks = tracks[:]
    pairs: list[tuple[Track, PoseDetection]] = []

    for det in detections:
        best_iou = 0.0
        best_track: Track | None = None
        for tr in unmatched_tracks:
            iou = _iou_xyxy(tr.xyxy, det.xyxy)
            if iou > best_iou:
                best_iou = iou
                best_track = tr

        if best_track is not None and best_iou >= track_iou_thresh:
            unmatched_tracks.remove(best_track)
            best_track.xyxy = det.xyxy
            best_track.last_seen_ts = now_ts
            pairs.append((best_track, det))
        else:
            new_id = (max((t.track_id for t in tracks), default=0) + 1) if tracks else 1
            tr = Track(track_id=new_id, xyxy=det.xyxy, cheat_streak=0, last_seen_ts=now_ts)
            tracks.append(tr)
            pairs.append((tr, det))

    return pairs


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Webcam/video pose monitor using YOLOv8 pose. Flags 'CHEATING' via simple "
            "head-turn + body-tilt heuristics. Use only with notice/consent and human review."
        )
    )
    parser.add_argument(
        "--source",
        default="0",
        help="Webcam index (e.g. 0) or path to a video file.",
    )
    parser.add_argument(
        "--model",
        default="yolov8n-pose.pt",
        help="Ultralytics pose model weights path/name (e.g. yolov8n-pose.pt).",
    )
    parser.add_argument("--device", default="cpu", help="Ultralytics device (e.g. 'cpu', '0').")
    parser.add_argument("--conf", type=float, default=0.4, help="Confidence threshold.")
    parser.add_argument("--imgsz", type=int, default=640, help="Inference image size.")
    parser.add_argument(
        "--resize",
        nargs=2,
        type=int,
        metavar=("W", "H"),
        default=(800, 600),
        help="Resize frames for display/inference (W H).",
    )
    parser.add_argument(
        "--min-kp-conf",
        type=float,
        default=0.4,
        help="Minimum keypoint confidence to use a joint.",
    )
    parser.add_argument(
        "--head-ratio",
        type=float,
        default=0.22,
        help="Head-turn threshold: eye_distance / shoulder_width (or bbox width) below this is flagged.",
    )
    parser.add_argument(
        "--tilt-deg",
        type=float,
        default=18.0,
        help="Body-tilt threshold in degrees (shoulder line vs horizontal).",
    )
    parser.add_argument(
        "--hold-frames",
        type=int,
        default=3,
        help="Frames of consecutive suspicion before 'CHEATING' (shows 'SUSPECT' before that).",
    )
    parser.add_argument(
        "--track-iou",
        type=float,
        default=0.3,
        help="IoU threshold to keep a stable ID across frames.",
    )
    args = parser.parse_args()

    cap = _open_video_source(args.source)
    if not cap.isOpened():
        raise SystemExit(f"Could not open source: {args.source}")

    model = YOLO(args.model)
    prev_time = 0.0
    tracks: list[Track] = []

    window_name = "Cheating Detection (Pose)"
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break

            w, h = args.resize
            frame = cv2.resize(frame, (int(w), int(h)))

            results = model.predict(
                source=frame,
                conf=float(args.conf),
                imgsz=int(args.imgsz),
                device=args.device if args.device else None,
                verbose=False,
            )
            result = results[0] if results else None
            detections = _extract_pose_detections(result) if result is not None else []

            now_ts = time.time()
            pairs = _assign_tracks(
                tracks,
                detections,
                track_iou_thresh=float(args.track_iou),
                now_ts=now_ts,
            )

            for tr, det in pairs:
                cheating_now, reasons = _analyze_pose(
                    det,
                    min_kp_conf=float(args.min_kp_conf),
                    head_ratio_thresh=float(args.head_ratio),
                    tilt_deg_thresh=float(args.tilt_deg),
                )
                if cheating_now:
                    tr.cheat_streak += 1
                else:
                    tr.cheat_streak = 0

                if tr.cheat_streak >= int(args.hold_frames):
                    label = "CHEATING"
                    color = (0, 0, 255)
                elif cheating_now:
                    label = "SUSPECT"
                    color = (0, 165, 255)
                else:
                    label = "NORMAL"
                    color = (0, 255, 0)

                x1, y1, x2, y2 = det.xyxy
                cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)

                reason_text = f" | {reasons[0]}" if reasons else ""
                cv2.putText(
                    frame,
                    f"#{tr.track_id} {label}{reason_text}",
                    (x1, max(18, y1 - 8)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.55,
                    color,
                    2,
                    cv2.LINE_AA,
                )

                for kp in det.keypoints_xy:
                    x, y = int(kp[0]), int(kp[1])
                    if x > 0 and y > 0:
                        cv2.circle(frame, (x, y), 3, (255, 255, 0), -1)

            # --- FPS overlay ---
            curr_time = time.time()
            fps = 1.0 / (curr_time - prev_time) if prev_time else 0.0
            prev_time = curr_time
            cv2.putText(
                frame,
                f"FPS: {fps:.1f}   (q to quit)",
                (10, 26),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (0, 255, 255),
                2,
                cv2.LINE_AA,
            )

            cv2.imshow(window_name, frame)
            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break

            try:
                if cv2.getWindowProperty(window_name, cv2.WND_PROP_VISIBLE) < 1:
                    break
            except Exception:
                break
    finally:
        cap.release()
        cv2.destroyAllWindows()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

