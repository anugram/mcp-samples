#!/usr/bin/env python3
"""
OAK-D-Lite + DepthAI v3 + MCP server

Tools:
- camera_healthcheck: verify RGB + depth queues are producing frames
- scan_scene: detect people (OpenCV DNN MobileNet-SSD, no torch) + estimate min distance using aligned depth
- get_latest_status, get_history

Designed to be stable with DepthAI v3:
- uses dai.node.Camera (CAM_A/CAM_B/CAM_C), no XLinkOut
- requests outputs once, creates queues once
- starts pipeline inside context
"""

import logging
import os
import threading
import time
from dataclasses import dataclass, asdict
from typing import Any, Dict, List, Optional

import cv2
import numpy as np
from mcp.server.fastmcp import FastMCP

from oakd import build_pipeline

# -----------------------
# Shared state
# -----------------------
@dataclass
class ScanResult:
    ts: float
    people_count: int
    min_distance_m: Optional[float]
    note: str

LATEST: Optional[ScanResult] = None
HISTORY: List[ScanResult] = []
HISTORY_LOCK = threading.Lock()
MAX_HISTORY = 200

logger = logging.getLogger("oakd_mcp")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO)

# MobileNet-SSD VOC class mapping uses person = 15
PERSON_CLASS_ID = 15


# -----------------------
# Vision helpers
# -----------------------
def load_mobilenet_ssd(prototxt_path: str, model_path: str) -> cv2.dnn_Net:
    if not os.path.exists(prototxt_path):
        raise FileNotFoundError(f"prototxt not found: {prototxt_path}")
    if not os.path.exists(model_path):
        raise FileNotFoundError(f"caffemodel not found: {model_path}")
    try:
        return cv2.dnn.readNetFromCaffe(prototxt_path, model_path)
    except cv2.error as exc:
        raise RuntimeError(f"failed to load Caffe model: {exc}") from exc


def detect_people(
    net: cv2.dnn_Net,
    frame_bgr: np.ndarray,
    conf: float,
    min_height_ratio: float = 0.2,
    min_area_ratio: float = 0.02,
    min_aspect: float = 0.25,
    max_aspect: float = 0.8,
    nms_thresh: float = 0.3,
    detections: Optional[np.ndarray] = None,
) -> List[List[int]]:
    """OpenCV DNN MobileNet-SSD person detection. Returns xyxy boxes in pixels."""
    (H, W) = frame_bgr.shape[:2]
    blob = cv2.dnn.blobFromImage(
        cv2.resize(frame_bgr, (300, 300)),
        scalefactor=0.007843,
        size=(300, 300),
        mean=127.5,
    )
    if detections is None:
        net.setInput(blob)
        detections = net.forward()

    boxes: List[List[int]] = []
    scores: List[float] = []
    min_h_px = int(H * float(min_height_ratio)) if min_height_ratio else 0
    min_area_px = int(H * W * float(min_area_ratio)) if min_area_ratio else 0
    for i in range(detections.shape[2]):
        confidence = float(detections[0, 0, i, 2])
        if confidence < conf:
            continue
        class_id = int(detections[0, 0, i, 1])
        if class_id != PERSON_CLASS_ID:
            continue

        box = detections[0, 0, i, 3:7] * np.array([W, H, W, H])
        (x1, y1, x2, y2) = box.astype("int")
        x1 = max(0, min(W - 1, x1))
        x2 = max(0, min(W - 1, x2))
        y1 = max(0, min(H - 1, y1))
        y2 = max(0, min(H - 1, y2))
        if x2 <= x1 or y2 <= y1:
            continue
        bw = x2 - x1
        bh = y2 - y1
        if min_h_px and bh < min_h_px:
            continue
        if min_area_px and (bw * bh) < min_area_px:
            continue
        if min_aspect or max_aspect:
            ar = (bw / bh) if bh > 0 else 0.0
            if min_aspect and ar < min_aspect:
                continue
            if max_aspect and ar > max_aspect:
                continue
        boxes.append([x1, y1, x2, y2])
        scores.append(confidence)

    if nms_thresh and len(boxes) > 1:
        rects = [[b[0], b[1], b[2] - b[0], b[3] - b[1]] for b in boxes]
        idxs = cv2.dnn.NMSBoxes(rects, scores, conf, float(nms_thresh))
        if len(idxs) == 0:
            return []
        idxs = np.array(idxs).flatten().tolist()
        return [boxes[i] for i in idxs]

    return boxes


def estimate_min_distance(depth_mm: np.ndarray, boxes_xyxy: List[List[int]]) -> Optional[float]:
    """
    Sample a small ROI around bbox centers in the aligned depth map.
    Returns min distance among detected people in meters.
    """
    if depth_mm is None or depth_mm.size == 0:
        return None

    H, W = depth_mm.shape[:2]
    vals: List[float] = []

    for x1, y1, x2, y2 in boxes_xyxy:
        cx = (x1 + x2) // 2
        cy = (y1 + y2) // 2
        r = 10
        xa, xb = max(0, cx - r), min(W, cx + r)
        ya, yb = max(0, cy - r), min(H, cy + r)

        roi = depth_mm[ya:yb, xa:xb]
        roi = roi[(roi > 0) & (roi < 20000)]
        if roi.size:
            vals.append(float(np.median(roi)) / 1000.0)

    return min(vals) if vals else None


# -----------------------
# MCP tools
# -----------------------
mcp = FastMCP("oakd-occupancy")


@mcp.tool()
def get_latest_status() -> Dict[str, Any]:
    """Return latest scan result."""
    return asdict(LATEST) if LATEST else {"note": "No scans yet."}


@mcp.tool()
def get_history(limit: int = 10) -> Dict[str, Any]:
    """Return last N scan results."""
    lim = max(1, min(int(limit), 100))
    with HISTORY_LOCK:
        items = HISTORY[-lim:]
    return {"count": len(items), "items": [asdict(x) for x in items]}


@mcp.tool()
def camera_healthcheck(rgb_w: int = 640, rgb_h: int = 400) -> Dict[str, Any]:
    """
    Verify that RGB + depth queues produce frames within 2 seconds.
    Use this from n8n/Langflow to confirm the camera is alive before scan_scene.
    """
    try:
        pipeline, rgb_out, stereo = build_pipeline(rgb_size=(int(rgb_w), int(rgb_h)))
        q_rgb = rgb_out.createOutputQueue()
        q_depth = stereo.depth.createOutputQueue()
    except Exception as exc:
        logger.exception("camera_healthcheck init failed")
        return {"got_rgb": False, "got_depth": False, "note": f"init error: {exc}"}

    got_rgb = False
    got_depth = False

    with pipeline:
        pipeline.start()
        t0 = time.time()
        while pipeline.isRunning() and (time.time() - t0) < 2.0:
            got_rgb = got_rgb or q_rgb.has()
            got_depth = got_depth or q_depth.has()
            if got_rgb and got_depth:
                break
            time.sleep(0.01)

    return {
        "got_rgb": got_rgb,
        "got_depth": got_depth,
        "note": "ok" if (got_rgb and got_depth) else "queues not producing",
    }


@mcp.tool()
def scan_scene(
    prototxt_path: str = "models/MobileNetSSD_deploy.prototxt",
    model_path: str = "models/MobileNetSSD_deploy.caffemodel",
    duration_s: float = 1.5,
    conf: float = 0.30,
    rgb_w: int = 640,
    rgb_h: int = 400,
    rgb_fps: Optional[float] = None,
    exposure_us: Optional[int] = None,
    iso: Optional[int] = None,
    ae_comp: Optional[int] = None,
    min_height_ratio: float = 0.2,
    min_area_ratio: float = 0.02,
    min_aspect: float = 0.25,
    max_aspect: float = 0.8,
    nms_thresh: float = 0.3,
) -> Dict[str, Any]:
    """
    Detect people (OpenCV DNN MobileNet-SSD, no torch) and estimate min distance using aligned depth.
    """
    global LATEST, HISTORY

    duration_s = max(0.5, min(float(duration_s), 10.0))
    conf = max(0.05, min(float(conf), 0.95))

    try:
        net = load_mobilenet_ssd(prototxt_path, model_path)
        pipeline, rgb_out, stereo = build_pipeline(
            rgb_size=(int(rgb_w), int(rgb_h)),
            rgb_fps=rgb_fps,
            exposure_us=exposure_us,
            iso=iso,
            ae_comp=ae_comp,
        )
        q_rgb = rgb_out.createOutputQueue()
        q_depth = stereo.depth.createOutputQueue()
    except Exception as exc:
        logger.exception("scan_scene init failed")
        return {"note": f"init error: {exc}"}

    people_count_max = 0
    min_dist_best: Optional[float] = None

    with pipeline:
        pipeline.start()

        # Warm up: let auto-exposure settle and queues fill
        t0 = time.time()
        while pipeline.isRunning() and time.time() - t0 < 1.0:
            if q_rgb.has() and q_depth.has():
                break
            time.sleep(0.01)

        start = time.time()
        while pipeline.isRunning() and (time.time() - start) < duration_s:
            if not q_rgb.has() or not q_depth.has():
                time.sleep(0.01)
                continue

            frame = q_rgb.get().getCvFrame()
            depth_mm = q_depth.get().getFrame()

            # Ensure depth size matches RGB size (defensive)
            if depth_mm.shape[:2] != frame.shape[:2]:
                depth_mm = cv2.resize(
                    depth_mm,
                    (frame.shape[1], frame.shape[0]),
                    interpolation=cv2.INTER_NEAREST,
                )

            boxes = detect_people(
                net,
                frame,
                conf,
                min_height_ratio=min_height_ratio,
                min_area_ratio=min_area_ratio,
                min_aspect=min_aspect,
                max_aspect=max_aspect,
                nms_thresh=nms_thresh,
            )
            people_count_max = max(people_count_max, len(boxes))

            md = estimate_min_distance(depth_mm, boxes)
            if md is not None and (min_dist_best is None or md < min_dist_best):
                min_dist_best = md

    res = ScanResult(
        ts=time.time(),
        people_count=people_count_max,
        min_distance_m=min_dist_best,
        note="ok (depthai v3 Camera + opencv dnn MobileNetSSD)",
    )
    LATEST = res
    with HISTORY_LOCK:
        HISTORY.append(res)
        if len(HISTORY) > MAX_HISTORY:
            HISTORY[:] = HISTORY[-MAX_HISTORY:]

    return asdict(res)


@mcp.tool()
def debug_dump(
    prototxt_path: str = "models/MobileNetSSD_deploy.prototxt",
    model_path: str = "models/MobileNetSSD_deploy.caffemodel",
    conf: float = 0.20,
    rgb_w: int = 640,
    rgb_h: int = 400,
    out_path: str = "debug_rgb.jpg",
    return_b64: bool = True,
    rgb_fps: Optional[float] = None,
    exposure_us: Optional[int] = None,
    iso: Optional[int] = None,
    ae_comp: Optional[int] = None,
    min_height_ratio: float = 0.2,
    min_area_ratio: float = 0.02,
    min_aspect: float = 0.25,
    max_aspect: float = 0.8,
    nms_thresh: float = 0.3,
) -> Dict[str, Any]:
    """
    Capture one RGB frame, run detection, and save annotated image.
    Returns top detections with confidences and boxes.
    """
    import base64
    import os

    try:
        net = load_mobilenet_ssd(prototxt_path, model_path)
        pipeline, rgb_out, stereo = build_pipeline(
            rgb_size=(int(rgb_w), int(rgb_h)),
            rgb_fps=rgb_fps,
            exposure_us=exposure_us,
            iso=iso,
            ae_comp=ae_comp,
        )
        q_rgb = rgb_out.createOutputQueue()
        q_depth = stereo.depth.createOutputQueue()
    except Exception as exc:
        logger.exception("debug_dump init failed")
        return {"ok": False, "note": f"init error: {exc}", "out_path": out_path}

    detections_out: List[Dict[str, Any]] = []
    frame_bgr: Optional[np.ndarray] = None

    with pipeline:
        pipeline.start()
        t0 = time.time()
        while pipeline.isRunning() and (time.time() - t0) < 2.0:
            if q_rgb.has():
                frame_bgr = q_rgb.get().getCvFrame()
            time.sleep(0.01)

    if frame_bgr is None:
        return {
            "ok": False,
            "note": "no rgb frame",
            "out_path": out_path,
            "cwd": os.getcwd(),
        }

    (H, W) = frame_bgr.shape[:2]
    blob = cv2.dnn.blobFromImage(
        cv2.resize(frame_bgr, (300, 300)),
        scalefactor=0.007843,
        size=(300, 300),
        mean=127.5,
    )
    net.setInput(blob)
    detections = net.forward()
    boxes_person = detect_people(
        net,
        frame_bgr,
        conf,
        min_height_ratio=min_height_ratio,
        min_area_ratio=min_area_ratio,
        min_aspect=min_aspect,
        max_aspect=max_aspect,
        nms_thresh=nms_thresh,
        detections=detections,
    )

    for i in range(detections.shape[2]):
        confidence = float(detections[0, 0, i, 2])
        class_id = int(detections[0, 0, i, 1])
        if confidence < conf:
            continue
        box = detections[0, 0, i, 3:7] * np.array([W, H, W, H])
        (x1, y1, x2, y2) = box.astype("int")
        x1 = max(0, min(W - 1, x1))
        x2 = max(0, min(W - 1, x2))
        y1 = max(0, min(H - 1, y1))
        y2 = max(0, min(H - 1, y2))
        if x2 <= x1 or y2 <= y1:
            continue
        is_person = class_id == PERSON_CLASS_ID
        if is_person and [x1, y1, x2, y2] not in boxes_person:
            continue
        detections_out.append(
            {
                "class_id": class_id,
                "confidence": round(confidence, 4),
                "box": [int(x1), int(y1), int(x2), int(y2)],
            }
        )
        color = (0, 255, 0) if is_person else (0, 165, 255)
        cv2.rectangle(frame_bgr, (x1, y1), (x2, y2), color, 2)
        label = f"{class_id}:{confidence:.2f}"
        cv2.putText(
            frame_bgr,
            label,
            (x1, max(0, y1 - 6)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            color,
            1,
            cv2.LINE_AA,
        )

    saved = False
    try:
        saved = cv2.imwrite(out_path, frame_bgr)
    except Exception:
        saved = False

    b64_jpeg: Optional[str] = None
    if return_b64:
        ok, buf = cv2.imencode(".jpg", frame_bgr)
        if ok:
            b64_jpeg = base64.b64encode(buf.tobytes()).decode("ascii")

    return {
        "ok": True,
        "out_path": out_path,
        "saved": saved,
        "cwd": os.getcwd(),
        "count": len(detections_out),
        "detections": detections_out,
        "jpeg_b64": b64_jpeg,
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
