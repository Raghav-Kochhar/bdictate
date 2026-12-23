# bdictate

Hotkey dictation for Windows in one program, written entirely in [Blood](https://github.com/anomalyco/blood). Hold or tap Ctrl+Space, speak, and the text is pasted into the window that has focus. There is no clean-up, rewriting or LLM step, so fillers and repetitions stay in.

The speech model, [Cohere Transcribe 2 Nano](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano), is inside the program and runs on the CPU. It needs no GPU, no Python and no network. Every recording and its transcript are kept in a local folder, so you can fine-tune the model on your own voice later.

This project was called Verbatype and ran on Python and CUDA until version 0.1.0. bdictate is an independent project and is not affiliated with Cohere or Anomaly.

## Use

- **Hold** Ctrl+Space for 0.4 s or longer and let go to stop, or **tap** it to start and press it again to stop.
- A beep and a thin glow around the edges of the primary screen show the state: rose while recording, indigo while transcribing, green when a correction was saved, grey for 3 s if something failed. The start beep and the rose glow come once the microphone delivers sound, so wait for them before you speak; a Bluetooth headset takes about a second.
- The transcript is copied to the clipboard and pasted with Ctrl+V. This replaces whatever was on the clipboard. If you dictate again before the paste, it waits until you let go of Ctrl.
- If the model returns no text, `[no speech detected]` is pasted.
- A recording stops by itself after 10 minutes.
- **Correct a transcript:** fix the latest pasted transcript in place, select it and press Ctrl+Alt+C. It is saved to `data/corrections.jsonl` as the correction of your latest dictation. Selecting the unchanged transcript marks it as checked and correct. The selection is copied with Ctrl+Insert, and the previous clipboard text is put back afterwards.

## Build

You need Windows 10 or 11 on a CPU with AVX2, [Blood](https://github.com/anomalyco/blood) 0.0.21 with what it needs to build programs (Clang and the Windows SDK), and about 2 GB of disk while building.

```powershell
git clone https://github.com/Raghav-Kochhar/bdictate.git
cd bdictate
uvx --from huggingface_hub hf download CohereLabs/cohere-transcribe-2.0-nano model.safetensors tokenizer.json --local-dir models/nano
$env:BLOOD_CPU = "native"
blood build transcribe.main -o transcribe.exe
./transcribe.exe tool shrink models/nano models/nano-8bit     # 912 MB -> 473 MB, same text
blood build bdictate.main -o bdictate-dev.exe
./bdictate-dev.exe pack models/nano-8bit bdictate.exe
```

`bdictate.exe` (476 MB) is all you need to keep. `BLOOD_CPU=native` uses everything this computer's CPU has, so leave it out for a program that should also run on others.

`bdictate-dev.exe` has no model in it. For development, run it with `--model models/nano-8bit`; it has a console, while `bdictate.exe` opens no window.

Check with `blood check`, `blood test` and `blood lint`.

## Options

```
bdictate [--hotkey ctrl+space] [--correct-hotkey ctrl+alt+c] [--language en] [--data FOLDER] [--model FOLDER]
```

- `--hotkey`, `--correct-hotkey`: any of `ctrl`, `alt`, `shift`, `win` joined by `+` with one key: a letter, a digit, `space`, `enter`, `tab`, `pause`, `scrolllock` or `f1` to `f24`. While bdictate runs, no other program receives these combinations, so Ctrl+Space stops working as "trigger suggestion" in editors such as VS Code.
- `--language`: one of `ar`, `de`, `el`, `en`, `es`, `fr`, `it`, `ja`, `ko`, `nl`, `pl`, `pt`, `vi`, `zh`, or `auto`.
- `--data`: where recordings, transcripts and the log go. Default: `data` next to the program.
- `--model`: a folder with a model to use instead of the one inside the program.

## Start at login

Run this once in PowerShell from the folder with `bdictate.exe`. It starts bdictate at login, and starts it now:

```powershell
$dir = (Get-Location).Path
$action = New-ScheduledTaskAction -Execute "$dir\bdictate.exe" -WorkingDirectory $dir
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit 0 -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -Priority 4
Register-ScheduledTask -TaskName bdictate -Action $action -Trigger (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME) -Settings $settings
Start-ScheduledTask -TaskName bdictate
```

To pass options, add `-Argument` to the action. To stop it, run `Stop-ScheduledTask -TaskName bdictate`; to remove it from login, `Unregister-ScheduledTask -TaskName bdictate`. To uninstall, also delete the folder; copy `data/` out first if you want to keep your recordings.

## Your data

- Each dictation is saved as `data/<id>.wav` (16 kHz, 16-bit, mono; about 1.9 MB per minute) plus one line in `data/transcripts.jsonl`:

```json
{"id":"20261220-170610-976","created":"2026-12-20T17:06:10.976","audio":"20261220-170610-976.wav","audio_s":2.794,"text":"...","model":"cohere-transcribe-2.0-nano-8bit","language":"en","inference_ms":81}
```

- Each correction is one line in `data/corrections.jsonl`, with the `id`, `audio`, corrected `text`, `original` text and time `corrected`. `transcripts.jsonl` is never edited, so it stays the model's own output. If a recording is corrected twice, the later line wins.
- bdictate uploads nothing. Nothing is deleted either: `data/` holds everything you dictated, including anything private you said aloud. It is in `.gitignore`; keep it out of any fork you publish.
- Each transcript also goes through the Windows clipboard. If clipboard history (Win+V) is on, it is listed there, and if you have turned on clipboard sync across devices, Windows uploads it to your Microsoft account.
- `data/bdictate.log` gets one line per dictation (length and timing, not the text) and any errors.
- The recording is saved before it is transcribed, and the transcript before the paste, so a failure in a later step does not lose the earlier ones.

## Limits

- **Recognition errors:** the model still mishears words. On 93 of the author's own dictations (3503 words), about 1% of the words differed from what the full, four times larger Cohere Transcribe 2 wrote.
- **Silence:** a short recording with no speech can come back as an invented phrase such as "Yeah.". There is no voice-activity filter.
- **Busy CPU:** transcription takes longer while other programs use all cores.
- **Admin windows:** Windows does not let a normal program paste into a window that runs as administrator. The text stays on the clipboard; press Ctrl+V yourself.
- **Screens:** the glow is drawn on the primary screen only.

If it does not start, a message says why. Usually another copy is running and already has the hotkey.

## Files

| Path | What it does |
|---|---|
| `app/main.blood` | Hotkeys, and the order of work |
| `app/microphone.blood`, `app/keyboard.blood`, `app/clipboard.blood`, `app/glow.blood` | Recording, key presses, clipboard text, and the coloured edges |
| `app/records.blood` | The files in `data/` |
| `app/bundle.blood` | The model inside the program |
| `app/win.blood` | The Windows functions it calls |
| [`engine/`](engine/README.md) | The speech engine: how it works, its speed and accuracy |

## License

The code is MIT licensed; see [LICENSE](LICENSE). The model weights are not in this repository. Cohere publishes them under Apache-2.0; see the [model page](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano).
