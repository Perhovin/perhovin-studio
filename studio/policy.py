"""The thin layer over the models of LeRobot: loads one from a folder and asks it for the next actions."""
import os
import time
from pathlib import Path

import numpy as np

from .episodes import CAMERAS
from .safety import JOINTS

SIZE = (3, 480, 640)


class Unfit(Exception):
    """This model cannot lead this arm."""


class Policy:
    def __init__(self, folder, device=None):
        os.environ |= {"HF_HUB_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1", "TRANSFORMERS_OFFLINE": "1"}
        import torch
        from lerobot.configs.policies import PreTrainedConfig
        from lerobot.policies.factory import get_policy_class, make_pre_post_processors
        self._torch = torch
        config = PreTrainedConfig.from_pretrained(Path(folder))
        if config.type != "act":
            raise Unfit(f"the type of the model is {config.type}")
        cameras = {name.removeprefix("observation.images."): tuple(one.shape) for name, one in config.image_features.items()}
        state, action = config.robot_state_feature, config.action_feature
        if cameras != dict.fromkeys(CAMERAS, SIZE) or not state or tuple(state.shape) != (len(JOINTS),) or tuple(action.shape) != (len(JOINTS),):
            raise Unfit(f"it wants {cameras}, {state} and gives {action}")
        self.device = config.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        config.pretrained_backbone_weights = None               # they are in the file of the model already
        self._policy = get_policy_class(config.type).from_pretrained(Path(folder), config=config).to(self.device).eval()
        self._before, self._after = make_pre_post_processors(config, pretrained_path=str(folder), preprocessor_overrides={"device_processor": {"device": self.device}})
        self.length = config.chunk_size

    def ask(self, state, pictures):
        """state: 6 measured angles. pictures: {camera: RGB}. Returns the next actions, one row for each 1/30 s."""
        torch = self._torch
        batch = {"observation.state": torch.tensor(np.asarray(state), dtype=torch.float32)}
        for camera in CAMERAS:
            batch[f"observation.images.{camera}"] = torch.from_numpy(np.ascontiguousarray(pictures[camera])).permute(2, 0, 1).float() / 255
        with torch.inference_mode():
            return self._after(self._policy.predict_action_chunk(self._before(batch))).squeeze(0).float().cpu().numpy()

    def measure(self, count, pause=0.0):
        """Milliseconds of single answers to grey pictures. After a pause the graphics card is slower."""
        pictures, spent = dict.fromkeys(CAMERAS, np.full((*SIZE[1:], 3), 127, np.uint8)), []
        for _ in range(count):
            time.sleep(pause)
            began = time.perf_counter()
            self.ask([0.0] * len(JOINTS), pictures)
            spent.append((time.perf_counter() - began) * 1000)
        return spent


def delays(milliseconds):
    """The usual and the worst delay: half of the answers and 99 of 100 are not slower."""
    return {"usual": round(float(np.percentile(milliseconds, 50)), 1), "worst": round(float(np.percentile(milliseconds, 99)), 1), "count": len(milliseconds)}
