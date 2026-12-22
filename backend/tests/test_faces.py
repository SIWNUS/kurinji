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
