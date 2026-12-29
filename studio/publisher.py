"""The only process that sends anything to the internet. It starts when a person has pressed "Publish" and ends when the files are there."""
import logging
import logging.handlers
import os


def send(api, options):
    """Every file of the folder goes to the page, nothing else."""
    api.create_repo(options["page"], private=options["private"], exist_ok=True)
    api.upload_folder(repo_id=options["page"], folder_path=options["folder"], commit_message=options["message"])
    return {"page": f"https://huggingface.co/{options['page']}"}


def reason(error):
    status = getattr(getattr(error, "response", None), "status_code", None)
    if status in (401, 403):
        return "publish_key"
    return "publish_failed" if status else "publish_offline" if "onnect" in type(error).__name__ + str(error) else "publish_failed"


def main(commands, reports, options):
    handler = logging.handlers.RotatingFileHandler(options["log"], maxBytes=1_000_000, backupCount=1, encoding="utf-8")
    logging.basicConfig(level=logging.WARNING, handlers=[handler], format="%(asctime)s %(levelname)s %(message)s")
    os.environ |= {"HF_HUB_DISABLE_TELEMETRY": "1", "HF_HUB_DISABLE_PROGRESS_BARS": "1"}
    os.environ.pop("HF_HUB_OFFLINE", None)
    try:
        from huggingface_hub import HfApi
        reports.send(("sent", send(HfApi(token=options["key"]), options)))
    except Exception as error:
        logging.warning("%s", type(error).__name__)
        reports.send(("failed", {"code": reason(error), "details": f"{type(error).__name__}: {error}"[:600]}))
    commands.poll(10)            # until the program has read the answer
