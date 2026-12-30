# Burrito Bison Revenge recomp

Flash Player is gone. This turns your own copy of the Flash game Burrito Bison Revenge into a normal Windows program.

[![Download for Windows](https://img.shields.io/badge/Download-for%20Windows-2ea44f?style=for-the-badge&logo=windows)](https://github.com/limbodacious/burrito-bison-revenge-recomp/releases/latest/download/burrito-bison-revenge-recomp.zip)

Windows 10 or 11, 64-bit. Built and tried on Windows 11.

![License](https://img.shields.io/github/license/limbodacious/burrito-bison-revenge-recomp) ![Version](https://img.shields.io/github/v/release/limbodacious/burrito-bison-revenge-recomp) ![Downloads](https://img.shields.io/github/downloads/limbodacious/burrito-bison-revenge-recomp/total)

**You need your own copy of the game.** This download has no game files, art or sound. It is a builder: you give it your `.swf` file and it makes the program on your PC.

**Work in progress.** Menu, flight, shop, sound and saving run. There are still stalls, and on some Intel graphics chips the graphics driver can reset and close the game. The build steps have not yet been run start to finish on a clean PC.

## What it does

- Runs the game without a Flash player.
- Draws with Vulkan, DirectX 12 or OpenGL.
- Controller support, fullscreen and window sizes.
- Keeps your saves as files and imports old Flash saves.
- A `settings.ini` file for the options.

## What you need

- The original Kongregate file `bbr_k.swf` (8,590,579 bytes). Other versions are refused.
- A processor with AVX2 and BMI2 (most from 2015 on).
- About 6 GB of free space and an internet connection for the first build.

## Download and install

1. Click the green **Download for Windows** button above.
2. In your Downloads folder, right-click the zip and click **Extract All**. A short path such as `C:\games` works best.
3. In the extracted folder, drag your `bbr_k.swf` file onto **Build.bat**.
4. If Windows shows **Windows protected your PC**, click **More info**, then **Run anyway**. If it asks **Do you want to run this file?**, click **Run**.
5. Wait. The build needs 1.6 GB free while it runs, uses your Python and Node if you have them and downloads what is missing, and can take over half an hour on a slow PC. When it finishes it removes everything it only needed for building, which leaves a game of about 130 MB.
6. When you see **Done**, a folder opens. Double-click **BurritoBisonRevenge.exe**.

Keep the two `.dll` files next to the program. Do not share the built folder: the program contains the game.

## Use

- **Controller (XInput):** left stick or arrow buttons move the pointer, A clicks, X or right trigger is Space, Start or Back pauses.
- **Window:** F11 or Alt+Enter for fullscreen, F9 for the next window size.

### Settings

The first start writes `settings.ini` next to the program. Change a value and start the game again.

| Setting | Choices | What it does |
| --- | --- | --- |
| `renderer` | `auto`, `vulkan`, `dx12`, `opengl`, `software` | Which way it talks to the graphics chip |
| `smoothing` | `full`, `plain` | `full` draws edges as Flash does. `plain` is lighter on the chip |
| `fast_smoothing` | `1`, `0` | `0` draws full smoothing the older way |
| `reset_workaround` | `1`, `0` | Experimental try against driver resets |
| `vsync` | `1`, `0` | Match the screen's refresh |
| `show_fps` | `0`, `1` | Write the frame rate to the log |
| `mute` | `0`, `1` | No sound |
| `skip_intro` | `0`, `1` | Go straight to the game |
| `loading_bar` | `1`, `0` | Show the loading bar |
| `quiet_crowd` | `1`, `0` | The crowd before a launch at half volume |
| `original_shop` | `0`, `1` | `1` shows the shop without this port's changes |

### Saves

- They are in the `save` folder next to the program. The save before is kept as `.bak`.
- To import a Flash save, put its `.sol` files in `save` and start the game. If you add none, the game looks in your Flash and Ruffle folders for a further-along save.
- To restore, close the game and copy the `.bak` or `save/backup-...` files back.

## Troubleshooting

| You see | Fix |
| --- | --- |
| `Drag your bbr_k.swf file onto Build.bat.` | Drag the file onto `Build.bat` instead of double-clicking it |
| `Needs 1.6 GB free on this drive` | Free up space and run `Build.bat` again |
| `Could not download or verify Python.` | Check your internet connection, delete the `pytool` folder and try again |
| `This is the supported inner game but it lacks the intro.` | Use the original Kongregate `bbr_k.swf` |
| `Unsupported input.` or `Missing embedded ... movie` | Your file is a different version of the game. Use the original Kongregate `bbr_k.swf` |
| `Wrong SHA-256 for ...` while downloading | A download changed or broke. Extract a fresh copy and try again |
| `Need both original SWFRecomp.js and SWFRecomp.wasm` | The converter's website changed, see below |
| `already exists. Use tools/build_win.py all` | Run `Build.bat` again, it continues from the converted game |
| The program stops at once with an illegal instruction | Your processor is too old for this build |
| The screen flickers and the game closes | The graphics driver reset. Try `renderer = dx12` or `smoothing = plain` |

**The converter:** the game is converted by [SWFRecomp-CC](https://github.com/PeerInfinity/SWFRecomp-CC/tree/02621d76b28adefa2c7fb88a974fcf9f5797b559). Its website only serves the newest converter. If that changes, the builder stops. A saved copy of `SWFRecomp.js` and `SWFRecomp.wasm` from the December 26, 2026 version can go in a `recompiler` folder.

## For AI agents

```powershell
$env:NOPAUSE = "1"
git clone https://github.com/limbodacious/burrito-bison-revenge-recomp.git
cd burrito-bison-revenge-recomp
cmd /c .\Build.bat "C:\path\to\bbr_k.swf"
```

- The only argument is the full path of the user's own `bbr_k.swf`. Never download the game.
- Success: exit code 0 and a last line `Done: build\win\app\BurritoBisonRevenge.exe`.
- Failure: exit code 1 and a line starting `Build stopped.` or a compiler error above it.
- Check the file only, offline: `python -I tools/from_swf.py --check "C:\path\to\bbr_k.swf"` (needs Python 3.11 or later).

## Contributing

Report a fault in [Issues](https://github.com/limbodacious/burrito-bison-revenge-recomp/issues) with your graphics chip and what you did. Code changes are welcome as pull requests; never add game files.

## License

The port code and tools are [MIT](LICENSE) licensed, with notices for the upstream MIT code. Downloaded tools keep their own licenses. Burrito Bison Revenge belongs to Juicy Beast. This project is not affiliated with them and grants no rights to the game.
