# Producer

An AI stream producer that runs on your Windows PC next to OBS.
It is being built in steps. **So far: the overlay with counters, and OBS control from the control panel.**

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

## Connect it to OBS

1. In OBS, open **Tools → WebSocket Server Settings**.
2. Tick **Enable WebSocket server**. Leave the port at 4455 and leave authentication on.
3. Click **Show Connect Info** and copy the **Server Password**. Click OK.
4. In the Producer control panel, paste the password into the OBS box and click **Save password**. You only do this once.

The OBS box turns to **Connected** and shows your scenes, the sources in the current scene, your audio inputs, and recording and stream buttons.

- Click a scene to switch to it. Click a source to hide or show it. Click an audio input to mute or unmute it.
- **Undo** reverses the last thing, including scene switches, mutes and recording.
- **Start stream… / stop stream…** never acts by itself. A red box asks you to **Confirm** first, and it gives up after 30 seconds. Undo never touches the stream.

If OBS is closed, Producer keeps running and reconnects when OBS is back.

## Updating to a newer version

1. Close the black Producer window.
2. Download the new ZIP, right-click it → Properties → tick **Unblock** → OK.
3. Unzip it and copy everything inside over your existing Producer folder, choosing **Replace**.
   Your settings (`.env`) and saved counters (`data`) are not in the ZIP, so they are kept.
4. Double-click **start.bat**.

## Privacy and safety

- Producer only listens on your own PC (`127.0.0.1`). Nothing outside your PC can reach it.
- The overlay only ever receives what is visible on stream. The activity list stays in the control panel.
- Your settings, keys and OBS password live in `.env`, which is never uploaded and never sent to the overlay.
- Producer makes no sound.

## To stop

Close the black window.
