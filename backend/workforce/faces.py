"""Face matching behind one interface, with two liveness checks: signs of a screen or paper in the picture, and a head turn on request.

This is a convenience for shared phones, not certified biometric security. Uncertain results always go to a person.
"""
import base64
import importlib.util
import io
import json
import os
from functools import lru_cache

from django.conf import settings

SAME = 0.82  # the published threshold of the model, for a turned head against the same head
MATCH, UNSURE, MARGIN, LIVE = 0.92, 0.88, 0.02, 0.75
TURN = 0.12  # how far the nose must move between the eyes, as a part of their distance
FLAT = 0.94  # when the turned picture matches a flat copy of the first one this well, it was a photograph
PHOTOGRAPH = "This may be a photograph of a person"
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

    def turned(self, first, others, side):
        """Whether one of the later pictures shows the same person with the head turned to `side`, the person's own left or right.
        Returns "" for yes, "still" when no turn was seen, and "flat" when a flat picture was turned instead of a head."""
        return ""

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

    def find(self, image, larger=1):
        detect, _, _ = self.models()
        boxes, scores, _ = detect.run(image, larger, 0.0)
        boxes = [b for b, x in zip(boxes, scores) if x >= CLEAR]
        if not boxes:
            raise FaceProblem("No face was found. Move closer and face the light.")
        if len(boxes) > 1:
            sizes = sorted((b.area() for b in boxes), reverse=True)
            if sizes[1] > sizes[0] * 0.4:
                raise FaceProblem("More than one face is in the picture. Only one person at a time.")
        return max(boxes, key=lambda b: b.area())

    def numbers(self, image, box):
        _, shape, net = self.models()
        return [round(float(x), 6) for x in net.compute_face_descriptor(image, shape(image, box), 1)]

    def embed(self, image):
        box = self.find(image)
        if box.width() < 80:
            raise FaceProblem("The face is too small. Move closer.")
        return self.numbers(image, box)

    def everyone(self, image, smallest):
        import dlib
        import numpy as np

        detect, _, _ = self.models()
        image = np.ascontiguousarray(image)
        out = []
        boxes, scores, _ = detect.run(image, 0, 0.0)
        for b, x in zip(boxes, scores):
            if x < CLEAR or b.width() < smallest:
                continue
            vector = self.numbers(image, b)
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

    def points(self, image, box):
        """Both eyes, from left to right in the picture, and the nose."""
        import numpy as np

        _, shape, _ = self.models()
        p = np.array([(q.x, q.y) for q in shape(image, box).parts()], float)
        a, b = sorted((p[:2].mean(0), p[2:4].mean(0)), key=lambda v: v[0])
        return np.array([a, b, p[4]])

    def turned(self, first, others, side):
        import numpy as np

        found, box = "still", self.find(first)
        start, who, alive = self.points(first, box), self.numbers(first, box), liveness(first, box)
        for image in others:
            try:
                box = self.find(image, 0)
            except FaceProblem:
                continue  # turned too far for this one picture, or blurred
            now = self.points(image, box)
            # Seen by the camera, a person's own left is on the right.
            if (nose(now) - nose(start)) * (1 if side == "left" else -1) < TURN:
                continue
            scores = [v for v in (alive, liveness(image, box)) if v is not None]
            if flatness(first, start, image, now) >= FLAT or (scores and np.mean(scores) < LIVE):
                found = "flat"
            elif self.compare(who, self.numbers(image, box)) >= SAME:
                return ""
        return found


def nose(points):
    """Where the nose is between the eyes: about 0.5 when looking straight, towards 0 or 1 when the head is turned."""
    import numpy as np

    left, right, tip = points
    return float(np.dot(tip - left, right - left) / np.dot(right - left, right - left))


def flatness(first, a, second, b):
    """How well the second picture is explained as the first one, printed on something flat and seen at another angle. From 0 to 1.

    Tilting a photograph also moves the nose between the eyes, so that alone proves nothing. But every view of a flat picture
    can be laid exactly over every other. A head cannot: the nose hides one cheek and shows the other."""
    import cv2
    import numpy as np

    def grey(x):
        return cv2.GaussianBlur(cv2.cvtColor(x, cv2.COLOR_RGB2GRAY), (0, 0), 1.0)

    across = a[1] - a[0]
    size = 96
    u = across * 1.9 / size
    v = np.array([-u[1], u[0]])
    centre = (a[0] + a[1]) / 2 + np.array([-across[1], across[0]]) * 0.45
    cut = np.column_stack([u, v, centre - (u + v) * size / 2])
    face = cv2.warpAffine(grey(first), cut, (size, size), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    last = [0, 0, 1]
    guess = np.vstack([cv2.getAffineTransform(a.astype(np.float32), b.astype(np.float32)), last]) @ np.vstack([cut, last])
    try:
        score, _ = cv2.findTransformECC(face, grey(second), guess.astype(np.float32), cv2.MOTION_HOMOGRAPHY, (3, 60, 1e-4), None, 3)
    except cv2.error:
        return 0.0  # nothing flat fits at all
    return max(0.0, float(score))


@lru_cache
def sessions():
    """The two models look at the face with 2.7 and 4 times its size around it, for signs of a screen, paper or a hand holding it."""
    import onnxruntime as ort

    paths = [(os.path.join(settings.FACE_MODEL_DIR, name), scale) for name, scale in (("MiniFASNetV2.onnx", 2.7), ("MiniFASNetV1SE.onnx", 4.0))]
    return [(ort.InferenceSession(p, providers=["CPUExecutionProvider"]), scale) for p, scale in paths if os.path.exists(p)]


def liveness(image, box):
    """The average of both models: how likely it is that this is a person. One picture proves little, so callers use several."""
    import cv2
    import numpy as np

    h, w = image.shape[:2]
    bw, bh = box.width(), box.height()
    scores = []
    for s, wide in sessions():
        scale = min((h - 1) / bh, (w - 1) / bw, wide)
        cx, cy, nw, nh = box.left() + bw / 2, box.top() + bh / 2, bw * scale, bh * scale
        x1, y1 = max(0, min(cx - nw / 2, w - nw)), max(0, min(cy - nh / 2, h - nh))
        crop = image[int(y1):int(y1 + nh) + 1, int(x1):int(x1 + nw) + 1]
        x = cv2.resize(crop, (80, 80))[:, :, ::-1].astype(np.float32).transpose(2, 0, 1)[None]
        out = s.run(None, {s.get_inputs()[0].name: x})[0][0]
        e = np.exp(out - out.max())
        scores.append(float((e / e.sum())[1]))
    return sum(scores) / len(scores) if scores else None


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

    def turned(self, first, others, side):
        if any(b":photo" in x for x in others):
            return "flat"
        return "" if any(x.endswith(side.encode()) for x in others) else "still"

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
        return item if best >= UNSURE else None, best, PHOTOGRAPH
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


def turn_problem(first, others, side):
    """Why the head turn does not prove that a person is there. Empty when it does."""
    if side not in ("left", "right") or not others:
        return "The head turn was not recorded"
    try:
        seen = adapter().turned(picture(first), [picture(x) for x in others], side)
    except FaceProblem as e:
        return str(e)
    return {"": "", "still": "The head turn was not seen", "flat": PHOTOGRAPH}[seen]


def decode(b64):
    b64 = b64.split(",", 1)[-1]
    return base64.b64decode(b64, validate=False)
