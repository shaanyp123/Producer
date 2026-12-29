# Producer

An AI stream producer that runs on your Windows PC next to OBS.
It is being built in steps. **Step 1 (this version): the overlay and a counter you change from the control panel.**

## What you need

- Windows 10 or 11 with OBS Studio
- Python 3.12 from https://www.python.org/downloads/ (tick **Add python.exe to PATH** in the installer)

## Start it

Double-click **start.bat**. The first run takes a minute or two to set itself up.
A black window opens and stays open (that is Producer running), and the control panel opens in your browser.

## Add the overlay to OBS (once)

1. In OBS, click **+** under Sources and choose **Browser**.
2. URL: `http://127.0.0.1:4747/overlay`  Width: `1920`  Height: `1080`
3. Drag it to the top of the source list. Add it to each scene (Add Existing) so it sits over all of them.

## The control panel

Open `http://127.0.0.1:4747/panel` on your left monitor.
To have it inside OBS instead: **Docks → Custom Browser Docks**, name it Producer, and paste the same address.

## Try it

1. In the control panel, type `Deaths` and click **Add counter**. It appears on the overlay in OBS.
2. Click **+** and **−**. The number changes on stream.
3. Add another with name `Record` and parts `W, L` for a win/loss record.
4. Try **Hide**, **Remove**, the position menu, and **Undo**.
5. Close the black window and run start.bat again. Your counters come back.

## Privacy and safety

- Producer only listens on your own PC (`127.0.0.1`). Nothing outside your PC can reach it.
- The overlay only ever receives what is visible on stream. The activity list stays in the control panel.
- Your settings and keys live in `.env`, which is never uploaded.
- Producer makes no sound.

## To stop

Close the black window.
