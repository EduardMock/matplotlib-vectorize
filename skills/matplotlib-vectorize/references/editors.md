# Vector editors


| `editor` | Document | Opens with | Read-back |
|---|---|---|---|
| `vectorcraft` | `figures/<stem>.vectorcraft` | `vectorcraft` | `vectorcraft-cli` (`VECTORCRAFT_CLI` if not on PATH) |
| `inkscape` | `figures/<stem>.svg` | `inkscape` | figsync parses the SVG |
| `svg` | `figures/<stem>.svg` | nothing: the user opens it | figsync parses the SVG |

- figsync uses `attach(..., editor=...)`, else `FIGSYNC_EDITOR`, else VectorCraft if its CLI is found, else Inkscape
  if `inkscape` is on PATH, else `svg`.
- `FIGSYNC_OPEN` sets a different command to open the document.
- For `svg`: tell the user to keep the element ids and to save as SVG to the same file. Inkscape SVG and plain SVG
  both work. We tested Inkscape 1.3. We did not test Illustrator, Affinity Designer and Boxy SVG.
