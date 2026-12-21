# Verbatype

Hotkey dictation for Windows that pastes the speech model's transcript unedited. Hold or tap Ctrl+Space, speak, and the text is pasted into the window that has focus. There is no clean-up, rewriting or LLM step, so fillers and repetitions stay in.

Everything runs on your own NVIDIA GPU. Every recording and its transcript are kept in a local folder, so you can fine-tune the model on your own voice later.

It runs [Cohere Transcribe 2](https://huggingface.co/CohereLabs/cohere-transcribe-2.0) (the full model, as a [Q8_0 GGUF file](https://huggingface.co/handy-computer/cohere-transcribe-2.0-gguf)) through [transcribe.cpp](https://github.com/handy-computer/transcribe.cpp) 0.6.0 on CUDA. Verbatype is an independent project and is not affiliated with Cohere.

## Use

- **Hold** Ctrl+Space for 0.4 s or longer and let go to stop, or **tap** it to start and press it again to stop.
- A beep and a thin glow around the edges of the primary screen show the state: rose while recording, indigo while transcribing, grey for 3 s if something failed.
- The transcript is copied to the clipboard and pasted with Ctrl+V. This replaces whatever was on the clipboard.
- If the model returns no text, `[no speech detected]` is pasted.
- A recording stops by itself after 10 minutes.

## Requirements

- Windows 10 or 11, x64
- An NVIDIA GPU with about 2.5 GB of free VRAM and a current driver. The CUDA 12 libraries themselves are installed by `uv sync`.
- A microphone set as the default Windows input device
- [uv](https://docs.astral.sh/uv/), which also installs Python 3.14
- About 3.7 GB of disk: 2.35 GB for the model and 1.3 GB for the Python environment

## Setup

```powershell
git clone https://github.com/Raghav-Kochhar/verbatype.git
cd verbatype
uv sync
uvx --from huggingface_hub hf download handy-computer/cohere-transcribe-2.0-gguf cohere-transcribe-2.0-Q8_0.gguf --local-dir models
uv run dictate.py
```

The console stays empty unless startup fails. Loading takes 2 to 4 s; the service is ready when `dictate.log` shows a line starting with `ready`. Press Ctrl+C to stop it.

Options:

```
dictate.py [--hotkey ctrl+space] [--model models/<file>.gguf] [--language en]
```

- `--hotkey`: any of `ctrl`, `alt`, `shift`, `win` joined by `+` with one key: a letter, a digit, `space`, `enter`, `tab`, `pause`, `scrolllock` or `f1` to `f24`. Example: `ctrl+alt+d`. While the service runs, no other program receives this combination, so Ctrl+Space stops working as "trigger suggestion" in editors such as VS Code.
- `--model`: path to the GGUF file. Default: `models/cohere-transcribe-2.0-Q8_0.gguf`.
- `--language`: one of the model's 14 language codes: `ar`, `de`, `el`, `en`, `es`, `fr`, `it`, `ja`, `ko`, `nl`, `pl`, `pt`, `vi`, `zh`.

## Start at login

Run this once in PowerShell from the repo folder. It starts the service at login without a console window, and starts it now:

```powershell
$dir = (Get-Location).Path
$action = New-ScheduledTaskAction -Execute "$dir\.venv\Scripts\pythonw.exe" -Argument "`"$dir\dictate.py`"" -WorkingDirectory $dir
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit 0 -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName Verbatype -Action $action -Trigger (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME) -Settings $settings
Start-ScheduledTask -TaskName Verbatype
```

To pass options, add them after the script path in `-Argument`.

## Stop and uninstall

```powershell
Stop-ScheduledTask -TaskName Verbatype                          # stop until the next login
Unregister-ScheduledTask -TaskName Verbatype -Confirm:$false    # do not start at login any more
```

To uninstall, remove the task and delete the folder. The folder contains your recordings in `data/`; copy them out first if you want to keep them.

## Your data

- Each dictation is saved as `data/<id>.wav` (16 kHz, 16-bit, mono; about 1.9 MB per minute) plus one line in `data/transcripts.jsonl`:

```json
{"id": "20261220-170610-976", "created": "2026-12-20T17:06:10.976", "audio": "20261220-170610-976.wav", "audio_s": 2.794, "text": "...", "model": "cohere-transcribe-2.0-Q8_0.gguf", "language": "en", "inference_ms": 81}
```

- Nothing is uploaded: `dictate.py` makes no network calls. The only downloads are the two setup commands.
- Nothing is deleted either. `data/` grows until you clean it, and it holds everything you dictated, including anything private you said aloud. It is in `.gitignore`; keep it out of any fork you publish.
- `dictate.log` gets one line per dictation (length and timing, not the text) and any errors.
- The audio is saved before transcription and the transcript before the paste, so a failure in a later step does not lose the earlier ones.

## Performance

Measured on an RTX 3060 Laptop GPU (6 GB).

| Recording length | Transcription time in normal use |
|---|---|
| 2 to 6 s | 0.22 to 0.37 s |
| 14 to 25 s | 0.37 to 0.45 s |
| 32 to 35 s | about 0.7 s |
| 68 s | about 1.05 s |

- These are the times from 18 real dictations, each made after the GPU had been idle for a few seconds. An idle GPU drops to a low-power state, which adds about 275 ms. Without that, a 3 s recording takes about 70 ms.
- While idle, the service holds about 2.4 GB of VRAM, 32 MB of RAM and about 0.5% of one CPU core.
- Q8_0 is the default because the 4-bit files were never faster on this GPU and changed up to 24% of the words. CUDA was faster than Vulkan and CPU for every file tested.

## Limits

- **Recognition errors:** "verbatim" means the model's output is not edited afterwards. The model still mishears words.
- **Silence:** a recording of about 1 s or less with no speech can come back as an invented phrase such as "Thank you." or "I'm gonna go.". There is no voice-activity filter.
- **Admin windows:** Windows does not let a normal program paste into a window that runs as administrator. The text stays on the clipboard; press Ctrl+V yourself.
- **Screens:** the glow is drawn on the primary screen only.
- **Long recordings:** the model splits audio longer than 35 s at quiet points internally.
- **GPU only:** there is no CPU or non-NVIDIA fallback.

## Troubleshooting

- **It exits at once with `could not register ctrl+space`:** the hotkey is already registered, usually because another copy is running (for example the scheduled task). Stop that copy or pass another `--hotkey`.
- **Nothing happens on the hotkey:** check the last lines of `dictate.log`. Without a `ready` line, the model did not load: check that the file is in `models/` and that the GPU has 2.5 GB of free VRAM.
- **Grey glow:** that dictation failed. The recording is still in `data/` and the error is in `dictate.log`.

## License

The code is MIT licensed; see [LICENSE](LICENSE). The model weights are not included. Cohere publishes them under Apache-2.0; see the [model page](https://huggingface.co/CohereLabs/cohere-transcribe-2.0).
