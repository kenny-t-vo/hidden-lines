HL 0.1.8 changes how layers get their roles.

**Layers left out that hold solids.** HL leaves out layers with names such as Plans, 2D or Make2D, since they usually hold linework. When such a layer holds solids, an orange line under the list now names it with the count, so you can choose its role under **Draws as**.

**What Make2D drew is left out.** Make2D copies a layer's HL role onto the curves it makes, so HL drew those flat curves and said you had set them. It also drew them when the Make2D layer had been renamed. HL now knows Make2D's own layers (`Visible::Curves` and the like) whatever the layer above them is called, and ignores roles kept on the copies. To draw them anyway, set the role of the layer above.

**Roles remembered across models.** The roles you pick under **Draws as** become the first guess for layers of the same name in your other models, once you click Draw. The Why column says "set by you in another model". Leave out and Hides are never remembered. The list stays on this computer; the [README](https://github.com/kenny-t-vo/hidden-lines#readme) says how to clear it.

**More layer names known.** Names such as Landscape, Paving, Bench, Shelves and Skylight now get a role of their own instead of drawing as Building, and `03CONTEXT` reads as Context. Some names now give another role than in 0.1.7:

- Walls, doors, furniture and other parts of a building under a layer named Context, Neighbours, Surrounding or Adjacent draw as context.
- Road, Sidewalk, Park and Yard are ground.
- Base is ground on its own or in Site Base, Model Base and Terrain Base; Base Slab draws as Building.
- Layers named exactly Humans, Cutters, Image, Scale Bar, View Cone, Render Lights, Adiabatic Surfaces, Illuminance or Deleted are left out.

A role you set on a layer in the model still comes first, except on Make2D's copies.

**On Windows.** A role picked with the mouse now updates the Why column, the orange line and the object count at once; in 0.1.7 they stayed as they were until you clicked elsewhere, though Draw kept the pick. Labels show an ampersand in a layer, drawing or file name instead of dropping it.

To update from an earlier version, click Update for HiddenLines in the Package Manager and restart Rhino; HL keeps the Python and packages it downloaded and does not ask again. To install it, type `PackageManager` in Rhino, search for **HiddenLines**, click Install, and restart Rhino. Or download the package for your computer from the assets below:

- `hiddenlines-0.1.8-rh8_0-mac.yak`: a Mac, Apple silicon or Intel
- `hiddenlines-0.1.8-rh8_0-win.yak`: Windows 10 or 11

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
