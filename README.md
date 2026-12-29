# Perhovin Studio

A local Windows program for the robot arm SO-ARM101. It leads you from the first check of the arm to a tested model, step by step, and explains what each step is and why it is needed.

[![Film about Perhovin Studio](docs/film.webp)](https://huggingface.co/spaces/Perhovin/perhovin-studio)

[Watch it with music and try the score calculator](https://huggingface.co/spaces/Perhovin/perhovin-studio)

![The results of a trial with the range where the true success rate may be](docs/trials.png)

*The film and the pictures show the virtual arm and example data.*

## What it does

- **Explains.** The button "Help" on every screen says what this step is and why it is needed.
- **Leads.** The home screen always names the next step: check the arm, record, prepare the data, train, test, run.
- **Checks every recording** for missed frames, a frozen camera, jerks and still parts.
- **Tests honestly.** 7 of 10 does not mean 70%. The program shows where the true rate may be, whether a difference between two models may be chance, and how many attempts would show it.
- **Shows the way first.** You see the path of the arm before it moves.
- **Works without an arm.** A virtual arm (MuJoCo) takes the same commands.
- **Listens.** Commands by voice in English and Russian, recognized on your computer.
- **Stays local.** Recordings and models stay on your computer. Publishing a model on Hugging Face is a separate button.

| | |
|---|---|
| ![Help on the screen Data](docs/help.png) | ![The path before the arm moves](docs/coordinates.png) |
| ![Preparing the data](docs/data.png) | ![The virtual arm](docs/simulation.png) |

## State

The first public version. It was tested with the virtual arm. **This version has not been tried with a real arm yet.** It grew out of a program for one single task that I use with my own arm, and the code for the motors, cameras and safety comes from there.

**Before you use a real arm:** keep people and things out of its reach, stay near the power switch, start slowly, and try STOP first (the button or the key Esc). The program stops the arm in many cases, but it is no certified safety system. You use it at your own risk.

## What you need

- Windows 11 with Microsoft Edge
- An NVIDIA graphics card to train. It was tested on an RTX 4060 with 8 GB
- For a real arm: SO-ARM101 with a 5 V leader and a 12 V follower, a camera above the table and one on the gripper. The limits of voltage are set for these supplies, so another version of the arm is refused

## Install

Install [Git](https://git-scm.com) and [Miniforge](https://conda-forge.org/download), open "Miniforge Prompt" and run:

```
git clone https://github.com/Perhovin/perhovin-studio
cd perhovin-studio
conda create -y -n perhovin-studio python=3.12
conda activate perhovin-studio
pip install -r requirements.txt
python tools/get_speech.py
python -m studio
```

`get_speech.py` fetches the speech models and is only needed for the voice. `python tools/make_shortcut.py` puts a shortcut on the desktop. Only one program may hold the arm and the cameras, so close other robot programs first.

## A new project

1. **Projects → New project.** A name and one sentence are enough. Choose what the arm does: move to a place, put into something, stack, press, or anything else.
2. **Task.** Name the conditions and take a picture of each.
3. **Record** the episodes. The picture of the condition lies over the live one and shows where to put the things.
4. **Data → Train → Trials → Models → Run.**

Projects are folders in `PerhovinProjects`, on drive E: if there is one, otherwise in your home folder. Another place can be chosen on the screen "Projects".

## Parts

| Process | Files | What it does |
|---|---|---|
| main | `program.py`, `server.py`, `projects.py`, `task.py` and one file per screen | commands of the window, records, journal. The page is served on 127.0.0.1 only |
| arm | `arm_process.py`, `safety.py`, `guides.py`, `driving.py` | the only one with ports and cameras, 30 cycles per second. Every command to a motor goes through `safety.py` |
| data | `data_process.py`, `examine.py`, `datasets.py` | measures recordings, builds datasets |
| trainer, model | `trainer.py`, `model_process.py`, `policy.py` | LeRobot 0.7.1, ACT |
| voice, publisher, copy | `voice_process.py`, `publisher.py`, `project_copy.py` | run only when they are needed |

`studio/web` is the window: plain scripts without a build.

## Tests

```
python tests/run.py
node --test --test-concurrency=1 "tests/*.test.mjs"
```

The second line needs Node.js. The tests use a virtual arm, a hidden browser and folders of their own, never a real arm, camera or microphone. Keep the computer free meanwhile. In some tests a model answers on the processor. When it needs more than 2 s, the arm stops as it should and these tests fail. The tests of the voice are skipped, because their sound files were made with the voices of Windows and are not part of this repository.

## Licence

Apache-2.0. The model of the arm is from [TheRobotStudio/SO-ARM100](https://github.com/TheRobotStudio/SO-ARM100), training uses [LeRobot](https://github.com/huggingface/lerobot). All parts by others are in [NOTICE](NOTICE). An independent project, not made or approved by Seeed Studio, TheRobotStudio or Hugging Face.
