"""
DepthAI/OAK-D handling helpers.
"""

from typing import Any, Optional, Tuple

import depthai as dai


# force width/height to multiples of 16
# So if you pass 2104, it becomes 2096 (because 2096 is divisible by 16).
# Returns adjusted size.
# Why this exists for OAK-D: stereo depth / image pipelines often require dimensions aligned to 16 for internal memory / ISP / stereo block matching. This directly avoids errors like “width must be multiple of 16”.

def _align_to_multiple_of_16(w: int, h: int) -> Tuple[int, int]:
    w2 = max(16, (int(w) // 16) * 16)
    h2 = max(16, (int(h) // 16) * 16)
    return w2, h2

# set camera output size, but “compatibly” with different camera node versions
# Why this exists: DepthAI’s API has evolved. This makes the code more robust across versions / camera node types.
def _try_set_camera_output_size(cam: Any, w: int, h: int) -> None:
    # Takes a camera node (cam) and tries to set its output size
    for meth in ("setOutputSize", "setPreviewSize"):
        # Different DepthAI camera nodes / versions expose different methods. This tries both names.
        if hasattr(cam, meth):
            try:
                getattr(cam, meth)(int(w), int(h))
                return
            except Exception:
                pass

# set FPS if possible
# Attempt it; ignore failures.
def _try_set_camera_fps(cam: Any, fps: Optional[float]) -> None:
    if fps is None:
        return
    if hasattr(cam, "setFps"):
        try:
            cam.setFps(float(fps))
        except Exception:
            pass

# set exposure / ISO / AE compensation if possible
# Attempt it; ignore failures.
def _try_set_camera_controls(
    cam: Any,
    exposure_us: Optional[int],
    iso: Optional[int],
    ae_comp: Optional[int],
) -> None:
    # DepthAI cameras expose an “initial control” object for settings. If not available, bail out.
    try:
        ctrl = cam.initialControl
    except Exception:
        return
    if exposure_us is not None and iso is not None:
        try:
            # Manual exposure requires both exposure time AND ISO.
            ctrl.setManualExposure(int(exposure_us), int(iso))
            return
        except Exception:
            pass
    if ae_comp is not None:
        # If manual exposure works, it returns immediately (doesn’t also set AE comp).
        try:
            ctrl.setAutoExposureCompensation(int(ae_comp))
        except Exception:
            pass

# This function builds a complete DepthAI pipeline (a graph of nodes that runs on the OAK device).
def build_pipeline(
    rgb_size: Tuple[int, int] = (640, 384),
    rgb_fps: Optional[float] = None,
    exposure_us: Optional[int] = None,
    iso: Optional[int] = None,
    ae_comp: Optional[int] = None,
) -> Tuple[dai.Pipeline, Any, dai.node.StereoDepth]:
    """
    Returns:
      pipeline
      rgb_out_handle  (from cam_rgb.requestOutput)
      stereo node     (for depth output queue)
    """
    # This is the “empty graph” you’ll fill with nodes (cameras, stereo depth, neural nets, etc).
    pipeline = dai.Pipeline()

    # OAK-D-Lite uses CAM_A for RGB and CAM_B/C for mono stereo.
    # Take your desired RGB size and force it to multiples of 16.
    rgb_w, rgb_h = _align_to_multiple_of_16(rgb_size[0], rgb_size[1])
    mono_w, mono_h = rgb_w, rgb_h
    # Create 3 camera nodes and bind them to sockets
    cam_rgb = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_A)
    cam_left = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_B)
    cam_right = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_C)
    # Try to configure outputs + fps + exposure
    _try_set_camera_output_size(cam_rgb, rgb_w, rgb_h)
    _try_set_camera_output_size(cam_left, mono_w, mono_h)
    _try_set_camera_output_size(cam_right, mono_w, mono_h)
    _try_set_camera_fps(cam_rgb, rgb_fps)
    _try_set_camera_controls(cam_rgb, exposure_us, iso, ae_comp)
    
    # Create StereoDepth node
    stereo = pipeline.create(dai.node.StereoDepth)

    left_out = cam_left.requestOutput((mono_w, mono_h))
    right_out = cam_right.requestOutput((mono_w, mono_h))
    left_out.link(stereo.left)
    right_out.link(stereo.right)

    # Stereo defaults that trade quality for robustness.
    stereo.setRectification(True)
    stereo.setLeftRightCheck(True)
    stereo.setExtendedDisparity(True)
    stereo.setSubpixel(True)
    stereo.setOutputSize(mono_w, mono_h)

    # Align depth to RGB so depth coordinates match RGB frame coordinates.
    stereo.setDepthAlign(dai.CameraBoardSocket.CAM_A)

    # IMPORTANT: request RGB output ONCE and return that handle.
    rgb_out = cam_rgb.requestOutput((rgb_w, rgb_h))

    return pipeline, rgb_out, stereo
