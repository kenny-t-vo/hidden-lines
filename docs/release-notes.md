HL 0.1.9 changes the dialog. The drawings are the same as 0.1.8's.

**Smaller.** The dialog opens at 980 x 540, about half the area of 0.1.8's, and goes down to 660 x 420 with Cancel and Draw still in view. A larger window gives its room to the list of layers. On Windows, 0.1.8 could open with scroll bars both ways, and a small window pushed Draw and Cancel out of reach.

**One line of help.** The grey lines under the choices are gone. Point at a choice, or move to it with Tab, to read what it does below the list.

**More options and Advanced are folded.** **More options** holds Only within, Layers in the model and Colours from the model; while it is closed, its heading names the ones you have changed. **Advanced** opens by itself when a request file is loaded.

**What Draw will do.** The sentence beside Cancel and Draw says where the drawing goes. When every layer is left out, it says so; before, it still named a layer the drawing would go to.

**The list of layers.** A top layer with nothing of its own shows the role of its sublayers when they all draw alike, and Why reads "its sublayers".

**On Windows.** Each cell under **Draws as** shows an arrow, and one click opens its list, so changing a role takes two clicks. In 0.1.8 the cells looked like plain text and a change took four. The orange line is darker.

**Also.** The grey text is easier to read, on a Mac in dark mode above all. The results window's list grows with the window.

To update from an earlier version, click Update for HiddenLines in the Package Manager and restart Rhino; HL keeps the Python and packages it downloaded and does not ask again. To install it, type `PackageManager` in Rhino, search for **HiddenLines**, click Install, and restart Rhino. Or download the package for your computer from the assets below:

- `hiddenlines-0.1.9-rh8_0-mac.yak`: a Mac, Apple silicon or Intel
- `hiddenlines-0.1.9-rh8_0-win.yak`: Windows 10 or 11

**Mac.** Double-click the file. Rhino opens and installs it without showing a window; its command line says "Successfully installed HiddenLines". Quit Rhino and open it again.

**Windows.** In Rhino, type `-PackageManager`, choose Install, then Browse, and pick the file. Quit Rhino and open it again.

Then type `HL`: that is the command, and HiddenLines the package's name. The first time, it asks to download Python 3.12 and the packages the drawing runs on, once: about 120 MB, which take up to 700 MB of disk. The [README](https://github.com/kenny-t-vo/hidden-lines#readme) is the full guide: drawing, the layer roles and line weights, the drawing's layers in Rhino, and what to do when something goes wrong.

Known issues:

- HL draws only what the model holds: an open solid, a face crossing itself or two objects overlapping come out as broken, doubled or missing lines. The results window lists those objects so you can fix them.
- Large models are slow to export. A model of about 3,300 objects and 6.8 million triangles takes 15 to 20 minutes to export the first time, less when the same objects are exported again, and about a minute to draw.
- The same export drawn on a Mac and on Windows matches to within 0.1 pt, not byte for byte, and a sliver of edge where two objects' cuts meet can take the neighbouring object's weight.
- On Rhino 9 a few lines take a different weight from Rhino 8's, because its hidden-line engine returns some edges differently: under 0.4 percent of the line length on the one real model tried.
- Intel Macs have only been run under Rosetta on an Apple silicon Mac. HL's tests also pass on GitHub's Intel runner.

Report a problem from the link at the bottom of HL's dialog, with the log attached.
