# Set up Merlin Capture

You need one file, `MerlinCaptureV1.zip` (about 70 MB). You do not need a GitHub account, and you do not need to write any code. Get the file in one of two ways:

- **With internet:** [download MerlinCaptureV1.zip](https://github.com/Sankalpa-Raymondal/MerlinCapturePublic/releases/latest/download/MerlinCaptureV1.zip). It goes to your Downloads folder.
- **Without internet:** copy it from another laptop by USB stick or shared drive.

On the GitHub page, do not use “Source code” or the green “Code” button. Those files do not include what Windows needs.

| Laptop | Internet needed for setup? | Anything to install first? |
|---|---|---|
| **Windows** 10 or 11, 64-bit | No | No |
| **Mac**, macOS 14 or newer | Yes, the first time | Python |
| **Linux**, 64-bit | Yes, the first time | Python |

## Windows

1. Plug the camera into a USB port.
2. Right-click the zip file and choose **Properties**. If there is an **Unblock** box at the bottom, tick it and select **OK**. *This prevents a security warning later. If there is no such box, select Cancel.*
3. Right-click the zip file again and choose **Extract All…**, then **Extract**. *You see a new folder with a folder called `MerlinCapture` inside.*
4. Open the `MerlinCapture` folder. *You see `Start on Windows` and a few other items.*
5. Double-click **Start on Windows**. *A black window opens. After up to a minute, your browser opens with Merlin Capture.*
6. Look at the **Setup check** that appears. *Each line should say OK. If one does not, it tells you what to do.*
7. Select **Done**. *You see the live picture from the camera.*
8. If you see the laptop's own camera instead, choose the USB camera in the **Camera** list at the top.

Setup is finished. From now on, only step 5 is needed. Keep the black window open while you work, and close it to stop the app.

**If Windows shows “Windows protected your PC”:** select **More info**, then **Run anyway**. Windows shows this for any app that does not come from a registered company.

**If Windows asks about network access:** you can select **Cancel**. The app works only inside your laptop.

**For a shortcut on the desktop:** right-click **Start on Windows**, choose **Show more options**, then **Send to**, then **Desktop (create shortcut)**.

## Mac

1. Plug in the camera.
2. Go to [python.org/downloads](https://www.python.org/downloads/) and select the yellow download button. *A file ending in `.pkg` downloads.*
3. Open that file and follow the installer to the end. *It says the installation was successful.*
4. Double-click the Merlin zip file. *A `MerlinCapture` folder appears next to it.*
5. Open the folder and double-click **Start on Mac**. *macOS probably says it could not verify the file.* Select **Done**, not “Move to Trash”.
6. Open **System Settings**, then **Privacy & Security**, and scroll down. Next to “Start on Mac” select **Open Anyway**, and confirm. *This is needed once.*
7. Wait for the first setup. *A window shows “Setting up Merlin Capture”. After a few minutes your browser opens.*
8. When asked whether **Terminal** may use the camera, select **Allow**.
9. Look at the **Setup check**, then select **Done**. *You see the live picture.*

From now on, only double-click **Start on Mac**. It then works without internet.

## Linux

1. Plug in the camera.
2. Open a terminal and install Python. On Ubuntu: `sudo apt install python3 python3-venv`. Version 3.12 or newer is needed.
3. Unzip the file.
4. Right-click inside the `MerlinCapture` folder and choose **Open in Terminal**.
5. Type `./"Start on Linux.sh"` and press Enter. *After a few minutes your browser opens.*

## Move to another laptop

- **The app:** copy the zip and follow the steps above.
- **Your photos:** copy the whole save folder. It holds the photos, `photos.csv` and the deleted photos. In the app on the new laptop, choose the copied folder as **Save folder**.
- **What the app remembers** (optional, such as your list of locations): copy `settings.json` from the folder below to the same place on the new laptop, while the app is closed. Then choose the save folder again.

| Laptop | Folder with settings and the log |
|---|---|
| Windows | `%APPDATA%\MerlinCapture` (paste this into the address bar of File Explorer) |
| Mac | `~/Library/Application Support/MerlinCapture` (in Finder: **Go**, then **Go to Folder…**) |
| Linux | `~/.config/MerlinCapture` |

## Update to a newer version

1. Close the app.
2. Delete the old `MerlinCapture` app folder. *Your photos and settings are stored elsewhere. Only if you chose a save folder inside the app folder, move your photos out first.*
3. Unzip the new version and start it.

## Troubleshooting

**The app does not start**

- If the black window says files are missing, the zip was opened but not extracted. Do step 3 for Windows again.
- If the window says it is running but no browser opens, open your browser and go to `http://127.0.0.1:8765`.
- If antivirus software removed a file, unzip again and allow the app.
- Otherwise, send `log.txt` from the settings folder above to whoever supports you.

**No camera is found**

- Unplug the camera and plug it in again, directly into the laptop rather than through a hub. The app finds it within a few seconds.
- Close other programs that use a camera, such as Camera, Zoom or Teams.
- On Windows: **Settings**, **Privacy & security**, **Camera**. Turn on **Camera access** and **Let desktop apps access your camera**.
- On a Mac: **System Settings**, **Privacy & Security**, **Camera**. Turn on **Terminal**, then start the app again.
- On Linux: run `sudo usermod -aG video $USER`, then log out and in again.

**The wrong camera opens**

- Choose the right one in the **Camera** list at the top. The app remembers it.

**Photos do not save**

- Read the red message in the app. Usually the USB drive was removed, the disk is full, or the folder does not allow saving. Use **Browse** to choose another folder.
- If `photos.csv` is open in Excel, photos are still saved. Close Excel, and the list is updated within a few seconds.

**The clock is wrong**

- Select the clock at the top of the app. It shows the steps to fix it.

## Optional: for developers

Not needed to use the app. With Git and Python 3.12 or newer:

```
git clone https://github.com/Sankalpa-Raymondal/MerlinCapturePublic.git
cd MerlinCapturePublic
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt       # Windows: .venv\Scripts\pip
.venv/bin/python -m merlin_capture                  # add --simulated-camera to try it without a camera
.venv/bin/python -m pytest
.venv/bin/python packaging/build.py                 # makes the zip in dist/
```
