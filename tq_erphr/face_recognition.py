import base64
import json
import os
import threading

import numpy as np


_analyzer = None
_analyzer_lock = threading.Lock()
_antispoof_models = None
_antispoof_lock = threading.Lock()

_ANTISPOOF_DIR = os.path.join(os.path.dirname(__file__), "anti_spoof_models")
_ANTISPOOF_SPECS = [
	(2.7, 80, 80, "2.7_80x80_MiniFASNetV2.onnx"),
	(4.0, 80, 80, "4_0_0_80x80_MiniFASNetV1SE.onnx"),
]
_ANTISPOOF_REAL_THRESHOLD = 0.65


class FaceRecognitionError(Exception):
	pass


def _get_cv2():
	try:
		import cv2
		return cv2
	except ImportError as exc:
		raise FaceRecognitionError(
			f"OpenCV is not available on this server ({exc}). Install opencv-python-headless or libgl1."
		) from exc


def _get_analyzer():
	global _analyzer

	if _analyzer is None:
		with _analyzer_lock:
			if _analyzer is None:
				try:
					from insightface.app import FaceAnalysis
				except ImportError as exc:
					raise FaceRecognitionError(
						"InsightFace is not installed on the server"
					) from exc

				analyzer = FaceAnalysis(
					name="buffalo_l",
					allowed_modules=["detection", "recognition"],
					providers=["CPUExecutionProvider"],
				)
				analyzer.prepare(ctx_id=-1, det_size=(640, 640))
				_analyzer = analyzer

	return _analyzer


def decode_image(image_base64):
	if not image_base64:
		raise FaceRecognitionError("No selfie image was provided")

	if "," in image_base64:
		image_base64 = image_base64.split(",", 1)[1]

	try:
		image_bytes = base64.b64decode(image_base64, validate=True)
	except (ValueError, base64.binascii.Error) as exc:
		raise FaceRecognitionError("The selfie image is not valid base64") from exc

	if not image_bytes:
		raise FaceRecognitionError("The selfie image is empty")

	cv2 = _get_cv2()
	image_array = np.frombuffer(image_bytes, dtype=np.uint8)
	image = cv2.imdecode(image_array, cv2.IMREAD_COLOR)
	if image is None:
		raise FaceRecognitionError("The selfie image could not be decoded")

	return image


def extract_embedding(image):
	faces = _get_analyzer().get(image)

	if not faces:
		raise FaceRecognitionError("No face was detected in the selfie")
	if len(faces) > 1:
		raise FaceRecognitionError("The selfie must contain exactly one face")

	embedding = np.asarray(faces[0].embedding, dtype=np.float32)
	if embedding.size == 0:
		raise FaceRecognitionError("A face embedding could not be generated")

	norm = np.linalg.norm(embedding)
	if not np.isfinite(norm) or norm == 0:
		raise FaceRecognitionError("A valid face embedding could not be generated")

	return (embedding / norm).tolist()


def _get_antispoof_models():
	global _antispoof_models

	if _antispoof_models is None:
		with _antispoof_lock:
			if _antispoof_models is None:
				try:
					import onnxruntime as ort
				except ImportError as exc:
					raise FaceRecognitionError(
						"ONNX Runtime is not installed on the server"
					) from exc

				loaded = []
				for scale, out_h, out_w, fname in _ANTISPOOF_SPECS:
					model_path = os.path.join(_ANTISPOOF_DIR, fname)
					if not os.path.exists(model_path):
						raise FaceRecognitionError(
							f"Anti-spoofing model missing: {fname}"
						)
					sess = ort.InferenceSession(
						model_path, providers=["CPUExecutionProvider"]
					)
					loaded.append((scale, out_h, out_w, sess))
				_antispoof_models = loaded

	return _antispoof_models


def _crop_antispoof_patch(image, bbox_xywh, scale, out_w, out_h):
	"""Crop scaled context patch around face bbox (Silent-Face-Anti-Spoofing CropImage)."""
	src_h, src_w = image.shape[:2]
	x, y, box_w, box_h = bbox_xywh
	box_w = max(1, box_w)
	box_h = max(1, box_h)

	scale = min((src_h - 1) / box_h, min((src_w - 1) / box_w, scale))
	new_width = box_w * scale
	new_height = box_h * scale
	center_x = box_w / 2.0 + x
	center_y = box_h / 2.0 + y

	left_top_x = center_x - new_width / 2.0
	left_top_y = center_y - new_height / 2.0
	right_bottom_x = center_x + new_width / 2.0
	right_bottom_y = center_y + new_height / 2.0

	if left_top_x < 0:
		right_bottom_x -= left_top_x
		left_top_x = 0
	if left_top_y < 0:
		right_bottom_y -= left_top_y
		left_top_y = 0
	if right_bottom_x > src_w - 1:
		left_top_x -= right_bottom_x - src_w + 1
		right_bottom_x = src_w - 1
	if right_bottom_y > src_h - 1:
		left_top_y -= right_bottom_y - src_h + 1
		right_bottom_y = src_h - 1

	lx, ty = max(0, int(left_top_x)), max(0, int(left_top_y))
	rx, by = min(src_w - 1, int(right_bottom_x)), min(src_h - 1, int(right_bottom_y))
	patch = image[ty : by + 1, lx : rx + 1]
	if patch.size == 0:
		patch = image
	cv2 = _get_cv2()
	return cv2.resize(patch, (out_w, out_h))


def _softmax(logits):
	exp = np.exp(logits - np.max(logits, axis=-1, keepdims=True))
	return exp / np.sum(exp, axis=-1, keepdims=True)


def check_antispoof(image):
	"""
	Server-side Presentation Attack Detection using Silent-Face-Anti-Spoofing
	(MiniFASNetV2 + MiniFASNetV1SE ONNX ensemble) + basic face quality checks.
	Raises FaceRecognitionError if a spoof/replay/photo is detected.
	"""
	if image is None or image.size == 0:
		raise FaceRecognitionError("Empty image for anti-spoofing check")

	h, w = image.shape[:2]
	faces = _get_analyzer().get(image)
	if not faces:
		raise FaceRecognitionError("No face was detected in the selfie")
	if len(faces) > 1:
		raise FaceRecognitionError("The selfie must contain exactly one face")

	face = faces[0]
	det_score = float(getattr(face, "det_score", 1.0) or 1.0)
	if det_score < 0.62:
		raise FaceRecognitionError("Face quality too low. Please face the camera in good lighting.")

	bbox = getattr(face, "bbox", None)
	if bbox is None or len(bbox) != 4:
		raise FaceRecognitionError("Could not locate face bounding box for anti-spoofing")

	x1, y1, x2, y2 = [int(round(v)) for v in bbox]
	x1, y1 = max(0, x1), max(0, y1)
	x2, y2 = min(w, x2), min(h, y2)
	fw, fh = x2 - x1, y2 - y1
	if fw < 80 or fh < 80:
		raise FaceRecognitionError("Face is too small or far from the camera. Move closer.")

	# Reject severely blurred/defocused replay frames
	cv2 = _get_cv2()
	roi_gray = cv2.cvtColor(image[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
	if float(cv2.Laplacian(roi_gray, cv2.CV_64F).var()) < 12.0:
		raise FaceRecognitionError(
			"Spoof or blur detected: Image lacks natural facial detail. Hold camera steady in good light."
		)

	# Run Silent-Face-Anti-Spoofing ONNX ensemble (class 1 = Real Face, 0/2 = Spoof)
	models = _get_antispoof_models()
	bbox_xywh = [x1, y1, fw, fh]
	prediction = np.zeros((1, 3), dtype=np.float32)

	for scale, out_h, out_w, sess in models:
		patch = _crop_antispoof_patch(image, bbox_xywh, scale, out_w, out_h)
		# Silent-Face-Anti-Spoofing expects BGR float32 in [0, 255] with shape (1, 3, H, W)
		tensor = patch.transpose((2, 0, 1)).astype(np.float32)[None, ...]
		input_name = sess.get_inputs()[0].name
		logits = sess.run(None, {input_name: tensor})[0]
		prediction += _softmax(logits)

	avg_probs = prediction[0] / float(len(models))
	label = int(np.argmax(avg_probs))
	real_score = float(avg_probs[1])

	if label != 1 or real_score < _ANTISPOOF_REAL_THRESHOLD:
		raise FaceRecognitionError(
			f"Spoof detected (realness score {real_score:.2f}). Please verify with your live face directly — videos or photos on a screen are not allowed."
		)

	return {"is_real": True, "real_score": round(real_score, 4)}


def cosine_similarity(left_embedding, right_embedding):
	left = np.asarray(left_embedding, dtype=np.float32)
	right = np.asarray(right_embedding, dtype=np.float32)

	if left.size != right.size or left.size == 0:
		raise FaceRecognitionError("Stored and captured embeddings are incompatible")

	left_norm = np.linalg.norm(left)
	right_norm = np.linalg.norm(right)
	if not np.isfinite(left_norm) or not np.isfinite(right_norm):
		raise FaceRecognitionError("Invalid face embedding")
	if left_norm == 0 or right_norm == 0:
		raise FaceRecognitionError("Invalid face embedding")

	similarity = float(np.dot(left, right) / (left_norm * right_norm))
	return max(-1.0, min(1.0, similarity))


def parse_embedding(embedding):
	if isinstance(embedding, list):
		return embedding

	try:
		return json.loads(embedding)
	except (TypeError, json.JSONDecodeError) as exc:
		raise FaceRecognitionError("The stored face embedding is invalid") from exc
