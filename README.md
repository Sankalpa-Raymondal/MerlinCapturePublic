# Merlin Capture

Takes close-range photos of building defects and records the distance, location and time of each one. It runs on your own laptop, in the browser, and works without internet.

**First time on this laptop?** [Download MerlinCaptureV1.zip](https://github.com/Sankalpa-Raymondal/MerlinCapturePublic/releases/latest/download/MerlinCaptureV1.zip), then follow [SETUP](SETUP.md). On Windows there is nothing else to install.

## Take photos

1. Double-click **Start on Windows** (or **Start on Mac**). Keep the window that opens.
2. Type the **distance** and the **location**. The app remembers them, so later you only change what is different.
3. Press the **space bar** or select **Take photo**. A green **Saved** box shows the photo.

After typing in a box, press **Enter** first. Then the space bar takes photos again.

- **Location** becomes the start of the filename, and the training code uses it to tell sites apart. Use one name per building. The app suggests names you used before.
- **GPS** is optional. Hold your finger on the spot in your phone's map app, copy the numbers, and paste them. GPS is remembered for each location.
- **Notes** stay for the next photo until you change them.

## Look at photos and delete them

Select a photo under **Previous photos**. Use the arrow keys to go to the next one. **Delete** moves a photo to the `_deleted` folder inside your save folder. To get it back, move it back to the save folder.

## What is saved

`Blk123-Tampines_20261216-143205_150cm_001.jpg` means location, date and time, distance, and a number that never repeats within a folder.

All details are stored inside the photo itself and in `photos.csv`, which opens in Excel. `time_verified` says whether the laptop's clock had been compared with internet time. If the clock was wrong, the photo has the correct time, and `clock_correction_s` shows by how many seconds it was corrected.

## The clock

| Clock at the top | Meaning |
|---|---|
| Green, “Time verified” | The clock was compared with internet time and is right. This counts for up to 12 hours after going offline, while the app stays open. |
| Red, “Laptop clock is wrong” | Photos get the correct time. Select the clock to see how to fix the laptop. |
| Brown, “Time not verified” | No internet since the app was started. Photos use the laptop's time. |

**Tip:** start the app while you still have wifi, then go out to the wall.
