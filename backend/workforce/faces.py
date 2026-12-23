"""Face matching behind one interface, with a passive liveness check.

This is a convenience for shared phones, not certified biometric security. Uncertain results always go to a person.
"""
import base64
import importlib.util
import io
import json
import os
from functools import lru_cache

from django.conf import settings

MATCH, UNSURE, MARGIN, LIVE = 0.92, 0.88, 0.02, 0.75
CLEAR = 0.3  # below this the detector often means a badge, a logo or a pattern, not a face


class FaceProblem(Exception):
    pass


class Adapter:
    name = ""

    def embed(self, image):
        """One face as a list of numbers. Raises FaceProblem when there is not exactly one clear face."""
        raise NotImplementedError

    def live(self, image):
        """How likely it is that this is a person and not a photograph of one, from 0 to 1. None when it cannot tell."""
        return None

    def everyone(self, image, smallest):
        """Every face at least this many pixels wide, as (box, numbers, liveness). For cameras, where several people pass at once."""
        raise NotImplementedError

    def compare(self, a, b):
        """Closeness from 0 to 1. The same person is usually above MATCH."""
        raise NotImplementedError


def load(data):
    import numpy as np
    from PIL import Image, ImageOps

    im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    im.thumbnail((800, 800))
    return np.array(im)


class Dlib(Adapter):
    name = "dlib-resnet-v1"

    @staticmethod
    @lru_cache
    def models():
        import dlib

        # The package's own import needs pkg_resources, which current Python installs no longer have, so only its files are used.
        folder = os.path.join(importlib.util.find_spec("face_recognition_models").submodule_search_locations[0], "models")
        return (dlib.get_frontal_face_detector(), dlib.shape_predictor(os.path.join(folder, "shape_predictor_5_face_landmarks.dat")),
                dlib.face_recognition_model_v1(os.path.join(folder, "dlib_face_recognition_resnet_model_v1.dat")))

    def find(self, image):
        detect, _, _ = self.models()
        boxes, scores, _ = detect.run(image, 1, 0.0)
        boxes = [b for b, x in zip(boxes, scores) if x >= CLEAR]
        if not boxes:
            raise FaceProblem("No face was found. Move closer and face the light.")
        if len(boxes) > 1:
            sizes = sorted((b.area() for b in boxes), reverse=True)
            if sizes[1] > sizes[0] * 0.4:
                raise FaceProblem("More than one face is in the picture. Only one person at a time.")
        return max(boxes, key=lambda b: b.area())

    def embed(self, image):
        _, shape, net = self.models()
        box = self.find(image)
        if box.width() < 80:
            raise FaceProblem("The face is too small. Move closer.")
        return [round(float(x), 6) for x in net.compute_face_descriptor(image, shape(image, box), 1)]

    def everyone(self, image, smallest):
        import dlib
        import numpy as np

        detect, shape, net = self.models()
        image = np.ascontiguousarray(image)
        out = []
        boxes, scores, _ = detect.run(image, 0, 0.0)
        for b, x in zip(boxes, scores):
            if x < CLEAR or b.width() < smallest:
                continue
            vector = [round(float(x), 6) for x in net.compute_face_descriptor(image, shape(image, b), 1)]
            box = b.intersect(dlib.rectangle(0, 0, image.shape[1] - 1, image.shape[0] - 1))
            out.append(((box.left(), box.top(), box.right(), box.bottom()), vector, liveness(image, b)))
        return out

    def compare(self, a, b):
        import numpy as np

        # The published threshold for this model is a distance of 0.6. Mapped so that 0.6 is 0.82 and 0.4 is 0.92.
        d = float(np.linalg.norm(np.array(a) - np.array(b)))
        return max(0.0, 1 - 0.5 * d * d)

    def live(self, image):
        return liveness(image, self.find(image))


@lru_cache
def session():
    path = os.path.join(settings.FACE_MODEL_DIR, "MiniFASNetV2.onnx")
    if not os.path.exists(path):
        return None
    import onnxruntime as ort

    return ort.InferenceSession(path, providers=["CPUExecutionProvider"])


def liveness(image, box):
    """MiniFASNet looks at the face with some background (2.7 times the face) for signs of a screen or paper."""
    s = session()
    if s is None:
        return None
    import cv2
    import numpy as np

    h, w = image.shape[:2]
    bw, bh = box.width(), box.height()
    scale = min((h - 1) / bh, (w - 1) / bw, 2.7)
    cx, cy, nw, nh = box.left() + bw / 2, box.top() + bh / 2, bw * scale, bh * scale
    x1, y1 = max(0, min(cx - nw / 2, w - nw)), max(0, min(cy - nh / 2, h - nh))
    crop = image[int(y1):int(y1 + nh) + 1, int(x1):int(x1 + nw) + 1]
    x = cv2.resize(crop, (80, 80))[:, :, ::-1].astype(np.float32).transpose(2, 0, 1)[None]
    out = s.run(None, {s.get_inputs()[0].name: x})[0][0]
    e = np.exp(out - out.max())
    return float((e / e.sum())[1])


class Fake(Adapter):
    """For tests: the image bytes say who it is, for example b'face:anna:live'."""

    name = "fake"

    def embed(self, image):
        parts = bytes(image).decode(errors="ignore").split(":")
        if parts[0] != "face":
            raise FaceProblem("No face was found.")
        return [float(ord(c)) for c in parts[1][:8].ljust(8)]

    def live(self, image):
        return 0.1 if b":photo" in bytes(image) else 0.99

    def everyone(self, image, smallest):
        return [((i * 100, 0, i * 100 + 90, 90), self.embed(x), self.live(x)) for i, x in enumerate(image.split(b"|")) if x.startswith(b"face:")]

    def compare(self, a, b):
        same = sum(x == y for x, y in zip(a, b)) / 8
        return 0.99 if same == 1 else 0.9 if same >= 0.8 else 0.3


def adapter():
    return Fake() if settings.FACE_ADAPTER == "fake" else Dlib()


def picture(data):
    if settings.FACE_ADAPTER == "fake":
        return data
    try:
        return load(data)
    except Exception:
        raise FaceProblem("The picture could not be read. Take it again.")


def pack(vector):
    return json.dumps(vector)


def best_match(probe, alive, known, alone=False):
    """Compares one face with [(numbers, item)]. Returns (item or None, score, reason). An empty reason means it is certain."""
    a = adapter()
    scored = sorted(((a.compare(probe, v), i) for i, (v, _) in enumerate(known)), reverse=True)
    if not scored:
        return None, None, "No registered face to compare with"
    best, item = scored[0][0], known[scored[0][1]][1]
    if alive is not None and alive < LIVE:
        return item if best >= UNSURE else None, best, "This may be a photograph of a person"
    if best < UNSURE:
        return None, best, "The face does not match anyone"
    if best < MATCH:
        return item, best, "The match is not certain"
    if not alone and len(scored) > 1 and best - scored[1][0] < MARGIN:
        return item, best, "Two people look alike"
    return item, best, ""


def identify(data, templates, claimed=None):
    """Returns (template or None, score, reason) for a picture with one face."""
    a = adapter()
    try:
        image = picture(data)
        probe = a.embed(image)
    except FaceProblem as e:
        return None, None, str(e)
    known = [(json.loads(t.data), t) for t in templates if t.adapter == a.name]
    return best_match(probe, a.live(image), known, claimed is not None)


def decode(b64):
    b64 = b64.split(",", 1)[-1]
    return base64.b64decode(b64, validate=False)
