# Burrito Bison Revenge recomp

Flash Player is gone. This turns your own copy of the Flash game Burrito Bison Revenge into a normal Windows program.

[![Download for Windows](https://img.shields.io/badge/Download-for%20Windows-2ea44f?style=for-the-badge&logo=windows)](https://github.com/limbodacious/burrito-bison-revenge-recomp/releases/latest/download/burrito-bison-revenge-recomp.zip)

Windows 10 or 11, 64-bit. Built and tried on Windows 11.

![License](https://img.shields.io/github/license/limbodacious/burrito-bison-revenge-recomp) ![Version](https://img.shields.io/github/v/release/limbodacious/burrito-bison-revenge-recomp) ![Downloads](https://img.shields.io/github/downloads/limbodacious/burrito-bison-revenge-recomp/total)

**You need your own copy of the game.** Apart from the icon, this download has no game files, art or sound. The first time you open it, it makes them from your `.swf` file, on your PC.

**Work in progress.** Menu, flight, shop, sound and saving run. There are still stalls, and on some Intel graphics chips the graphics driver can reset and close the game.

## What it does

- Runs the game without a Flash player.
- Draws with Vulkan, DirectX 12 or OpenGL.
- Controller support, fullscreen and window sizes.
- Keeps your saves as files and imports old Flash saves.
- Fills a wide screen, draws sharper art and turns the loud crowd down.
- Hides the ads and website buttons. You can bring them back.
- Pauses when you switch to another window and shakes the controller on big hits.
- Keeps full speed on a slow PC by skipping pictures.
- Writes your best times and lifetime totals to `records.txt` next to the program.
- A `settings.ini` file with a plain explanation above every option.

## What you need

- The original Kongregate file `bbr_k.swf` (8,590,579 bytes). Other versions are refused.
- A processor with AVX2 and BMI2 (most from 2015 on).
- 400 MB of free space and 1 GB of free memory.

## Download and install

1. Click the green **Download for Windows** button above.
2. In your Downloads folder, right-click the zip and click **Extract All**.
3. Put your `bbr_k.swf` file in the extracted folder.
4. Double-click **BurritoBisonRevenge.exe**. If Windows shows **Windows protected your PC**, click **More info**, then **Run anyway**.
5. Wait for the progress window. It makes the game's art and sound from your file, then draws its pictures for your screen. This happens once.
6. The game opens.

Keep all the files of the folder together. Do not share the `game-data` and `save` folders: they hold the game's art.

## Use

- **Mouse and keyboard:** click or press Space to launch and to slam down, P pauses.
- **Controller (XInput):** left stick or arrow buttons move the pointer, A clicks, X or right trigger is Space, Start or Back pauses.
- **Window:** F11 or Alt+Enter for fullscreen, F9 for the next window size.

### Settings

1. Start the game once. It writes `settings.ini` next to the program.
2. Close the game and open `settings.ini`. Each option has an explanation above it.
3. Change the word or number after the `=`, save the file and start the game again.

Delete `settings.ini` to go back to the defaults. These are the ones people change most; the default comes first.

| Setting | Choices | What it does |
| --- | --- | --- |
| `widescreen` | `1`, `0` | Fill a wide screen, or keep the original narrower picture |
| `skip_intro` | `0`, `1` | `1` goes straight to the title screen |
| `mute` | `0`, `1` | `1` turns off all sound |
| `music_volume`, `sound_volume` | `100` | How loud the music and the sounds are, in percent |
| `quiet_crowd` | `1`, `0` | `1` makes the cheering crowd half as loud |
| `song_1` to `song_4` | `33`, `33`, `33`, `0` | How often each song plays during a flight. `0` is never |
| `game_speed` | `100` | Speed in percent. `50` is half speed, the slowest |
| `pause_when_away` | `1`, `0` | `1` pauses the flight when you switch to another window |
| `rumble` | `1`, `0` | `1` shakes the controller on big hits |
| `flight_timer` | `auto`, `1`, `0` | A clock for your flight. `auto` shows it after you beat the game |
| `original_shop` | `0`, `1` | `1` brings back the ads, logos and website buttons |
| `juicy_beast_logo` | `auto`, `1`, `0` | `1` shows the JUICY BEAST logo on the loading screen. `auto` does what `original_shop` says |
| `keep_speed` | `1`, `0` | On a slow PC, `1` skips pictures and keeps the speed, `0` slows the game down |
| `low_graphics` | `0`, `1` | `1` is rougher but much lighter on a slow PC |
| `renderer` | `auto`, `opengl`, `vulkan`, `dx12`, `software` | How the game talks to the graphics chip |

### Saves

- They are in the `save` folder next to the program. The save before is kept as `.bak`.
- To import a Flash save, put its `.sol` files in `save` and start the game. If you add none, the game looks in your Flash and Ruffle folders for a further-along save.
- To restore, close the game and copy the `.bak` or `save/backup-...` files back.

## Data

- **Where:** the `save` folder next to the program. The game owns it.
- **Look up or change:** in the game, or import `.sol` files as above.
- **Back up:** copy the `save` folder. **Restore:** see [Saves](#saves).
- The `.db` files under `build` are throwaway browser caches from building, not game data.

## Troubleshooting

| You see | Fix |
| --- | --- |
| It asks for your `bbr_k.swf` | Put the file in the game's folder, or pick it in the window that opens |
| It says the file is not the right one | Your file is a different version of the game. Use the original Kongregate `bbr_k.swf` (8,590,579 bytes) |
| A file in `game-data` is damaged or from another version | Delete the `game-data` folder and open the game again |
| The program stops at once with an illegal instruction | Your processor is too old for this build |
| The screen flickers and the game closes | The graphics driver reset. Try another `renderer`, then `low_graphics = 1` |
| The game is slow | Set `low_graphics = 1` in `settings.ini` |

## Build it yourself

You don't need this to play. It takes an internet connection and 1 GB of free space.

1. Download the source code and extract it to a short path such as `C:\games`.
2. Drag your `bbr_k.swf` file onto **Build.bat** and wait for **Done**. It uses your Python and Node if you have them and downloads what is missing.

| You see | Fix |
| --- | --- |
| `Drag your bbr_k.swf file onto Build.bat.` | Drag the file onto `Build.bat` instead of double-clicking it |
| `Needs 1 GB free on this drive` | Free up space and run `Build.bat` again |
| `Could not download or verify Python.` | Check your internet connection, delete the `pytool` folder and try again |
| `This is the supported inner game but it lacks the intro.` | Use the original Kongregate `bbr_k.swf` |
| `Unsupported input.` or `Missing embedded ... movie` | Your file is a different version of the game. Use the original Kongregate `bbr_k.swf` |
| `Wrong SHA-256 for ...` while downloading | A download changed or broke. Extract a fresh copy and try again |
| `Need both original SWFRecomp.js and SWFRecomp.wasm` | The converter's website changed, see below |
| `already exists. Use tools/build_win.py all` | Run `Build.bat` again, it continues from the converted game |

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
