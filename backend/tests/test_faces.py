import numpy as np
import pytest

from workforce import faces


def test_the_real_models_load_and_refuse_a_picture_without_a_face():
    a = faces.Dlib()
    with pytest.raises(faces.FaceProblem):
        a.embed(np.full((300, 300, 3), 255, dtype=np.uint8))


def test_the_liveness_model_gives_a_score():
    import dlib

    noise = np.random.default_rng(1).integers(0, 255, (300, 300, 3), dtype=np.uint8)
    s = faces.liveness(noise, dlib.rectangle(80, 80, 220, 220))
    assert 0 <= s <= 1


def print_of(size=400):
    """Something with as much detail as a face, and three points on it standing for the eyes and the nose."""
    import cv2

    small = np.random.default_rng(4).integers(30, 225, (24, 24), dtype=np.uint8)
    grey = cv2.resize(small, (size, size), interpolation=cv2.INTER_CUBIC)
    return np.dstack([grey] * 3), np.array([[150.0, 170], [250, 170], [200, 225]])


def test_a_photograph_held_at_an_angle_is_flat():
    import cv2

    image, points = print_of()
    # Turned and tilted together, which moves the nose between the eyes as a real turn does.
    tilt = cv2.getPerspectiveTransform(np.float32([[0, 0], [400, 0], [400, 400], [0, 400]]), np.float32([[60, 20], [330, 70], [380, 370], [110, 330]]))
    seen = cv2.warpPerspective(image, tilt, (400, 400))
    moved = cv2.perspectiveTransform(points[None], tilt)[0]
    assert abs(faces.nose(moved) - faces.nose(points)) > 0.05
    assert faces.flatness(image, points, seen, moved) >= faces.FLAT


def test_something_with_depth_is_not_flat():
    import cv2

    image, points = print_of()
    y, x = np.mgrid[0:400, 0:400].astype(np.float32)
    # The middle stands out like a nose, so it moves further than the rest.
    shift = 28 * np.exp(-((x - 200) ** 2 + (y - 215) ** 2) / (2 * 40**2))
    seen = cv2.remap(image, x - shift, y, cv2.INTER_LINEAR)
    moved = points + [[0, 0], [0, 0], [27, 0]]
    assert faces.nose(moved) - faces.nose(points) > faces.TURN
    assert faces.flatness(image, points, seen, moved) < faces.FLAT


@pytest.fixture
def phone(w, settings, monkeypatch):
    """A shared phone with one registered worker. A picture is the text face:<name>, and a turned head adds its side."""
    import base64

    from core import services
    from workforce import kiosk
    from workforce.models import FaceTemplate, KioskDevice

    settings.FACE_ADAPTER = "fake"
    monkeypatch.setattr(services, "check_file", lambda *a, **k: "image/jpeg", raising=False)
    monkeypatch.setattr(kiosk, "save_photo", lambda *a, **k: None)
    b64 = lambda *names: [base64.b64encode(n.encode()).decode() for n in names]  # noqa: E731
    e = w.employee(code="W1")
    sup = w.user(w.employee(code="S1"), "site_supervisor", sites=[w.site])
    d = KioskDevice.objects.create(site=w.site, name="Gate", token_hash="x", activated_by=sup) if hasattr(KioskDevice, "token_hash") else KioskDevice.objects.create(site=w.site, name="Gate", activated_by=sup)
    kiosk.enrol(d, "W1", b64("face:anna", "face:anna"), True, sup, {"turn": "left", "frames": b64("face:anna:left")})
    assert FaceTemplate.objects.get().employee == e

    def punch(number, turn="left", frames=("face:anna:left",), image="face:anna", **more):
        return kiosk.punch(d, {"id": str(number), "image": b64(image)[0], "turn": turn, "frames": b64(*frames), **more})

    punch.device, punch.b64, punch.boss = d, b64, sup
    return punch


@pytest.mark.django_db
def test_the_phone_records_only_after_the_head_turned_as_asked(phone):
    from workforce.models import KioskReview, Punch

    assert phone(1, frames=("face:anna", "face:anna:right"), can_retry=True) == {"id": "1", "result": "again", "reason": "The head turn was not seen"}
    assert not Punch.objects.exists() and not KioskReview.objects.exists()
    assert phone(1)["result"] == "recorded" and Punch.objects.count() == 1
    assert phone(2, frames=("face:anna",))["reason"] == "The head turn was not seen"
    assert phone(3, frames=("face:anna:photo",))["reason"] == faces.PHOTOGRAPH
    assert phone(4, frames=())["reason"] == "The head turn was not recorded"
    assert phone(5, turn="up")["result"] == "review"
    assert Punch.objects.count() == 1 and KioskReview.objects.count() == 4


@pytest.mark.django_db
def test_a_photograph_cannot_be_registered_and_the_turn_can_be_switched_off(phone):
    from core.errors import Problem
    from core.models import Setting
    from workforce import kiosk

    with pytest.raises(Problem, match="photograph"):
        kiosk.enrol(phone.device, "S1", phone.b64("face:bela", "face:bela"), True, phone.boss, {"turn": "left", "frames": phone.b64("face:bela:photo")})
    with pytest.raises(Problem, match="not recorded"):
        kiosk.enrol(phone.device, "S1", phone.b64("face:bela", "face:bela"), True, phone.boss)
    Setting.objects.update_or_create(key="face-turn", defaults={"value": {"on": False}})
    assert phone(9, frames=())["result"] == "recorded"
