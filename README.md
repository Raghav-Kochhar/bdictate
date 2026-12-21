# Co-hear

Hotkey dictation for Windows that types exactly what you said. Hold or tap a hotkey, speak, and the verbatim transcript is pasted into whatever text field has focus. Every recording and its transcript are kept locally, so you can fine-tune the model on your own voice later.

It runs [Cohere Transcribe 2](https://huggingface.co/CohereLabs/cohere-transcribe-2.0) (full model, Q8_0 GGUF) on an NVIDIA GPU through [transcribe.cpp](https://github.com/handy-computer/transcribe.cpp). There is no clean-up, rewriting or LLM step: the text is the model's output as is.

Co-hear is an independent project and is not affiliated with Cohere.

## How it works

- **Hold** Ctrl+Space to record and let go to stop, or **tap** it once to start and tap again to stop.
- A short beep and a thin glow around the screen edges show the state: rose while recording, indigo while transcribing, grey if something failed.
- When transcription finishes, the text goes to the clipboard and is pasted with Ctrl+V. A recording with no speech pastes `[no speech detected]`.
- Each dictation is saved as `data/<id>.wav` (16 kHz mono) plus one line in `data/transcripts.jsonl`:

```json
{"id": "20261220-170610-976", "created": "2026-12-20T17:06:10.976", "audio": "20261220-170610-976.wav", "audio_s": 2.794, "text": "...", "model": "cohere-transcribe-2.0-Q8_0.gguf", "language": "en", "inference_ms": 81}
```

The whole service is one script, `dictate.py`, using Win32 calls through ctypes for the hotkey, clipboard, paste and glow.

## Requirements

- Windows 10 or 11, x64
- An NVIDIA GPU with about 2.5 GB of free VRAM and a driver recent enough for CUDA 12
- [uv](https://docs.astral.sh/uv/)

## Setup

```powershell
git clone https://github.com/Raghav-Kochhar/co-hear.git
cd co-hear
uv sync
uvx --from huggingface_hub hf download handy-computer/cohere-transcribe-2.0-gguf cohere-transcribe-2.0-Q8_0.gguf --local-dir models
uv run dictate.py
```

`uv sync` installs the CUDA build of transcribe.cpp from its GitHub release, with the CUDA runtime from pip. The model file is 2.2 GB.

Options:

```
dictate.py [--hotkey ctrl+space] [--model models/<file>.gguf] [--language en]
```

The hotkey takes `ctrl`, `alt`, `shift` and `win` plus a letter, digit, `space`, `enter`, `tab`, `pause`, `scrolllock` or `f1`-`f24`. Errors and a line per dictation go to `dictate.log`.

## Start at login

Run this once in PowerShell from the repo folder to start Co-hear at login without a console window:

```powershell
$dir = (Get-Location).Path
$action = New-ScheduledTaskAction -Execute "$dir\.venv\Scripts\pythonw.exe" -Argument "`"$dir\dictate.py`"" -WorkingDirectory $dir
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit 0 -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName Co-hear -Action $action -Trigger (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME) -Settings $settings
```

## Notes

- **Latency:** on an RTX 3060 Laptop GPU, a 3 s clip takes about 70 ms and an 86 s clip about 1 s once the GPU is awake. If the GPU has been idle for a few seconds it starts in a low-power state, which adds about 275 ms to the first transcription.
- **Silence:** a very short recording with no speech can come back as a made-up word such as "Thank you." or "Yeah.". This is the model's behaviour; there is no voice-activity filter.
- **Admin windows:** Windows does not let a normal program paste into a window running as administrator. The text is still on the clipboard.
- **Long recordings:** a recording stops by itself after 10 minutes. The model splits audio longer than about 35 s into pieces internally.
- **Quantization:** on this GPU, 4-bit files were not faster than Q8_0 and changed more words, so Q8_0 is the default.

## License

The code is MIT licensed; see [LICENSE](LICENSE). The model weights are not included and have their own license; see the model's Hugging Face page.
