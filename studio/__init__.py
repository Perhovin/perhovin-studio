"""Local program for one SO-ARM101 robot arm."""
import os

__version__ = "0.1"

# Nothing leaves the computer: libraries are told so before any of them is loaded.
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ["WANDB_MODE"] = "disabled"
