## Screenshots
- During development, whenever comparing three or more screenshots, create and inspect a labelled grid first. Reuse an existing grid if available. Open individual images or crops to check fine details.
- After a visible UI change, before the final reply, capture the affected screens into one labelled image and end with a real Markdown `file:///` link to it (not a relative path or backticks), plus the plan at its final path if you worked from one.
- A project's own capture command or rule wins. Otherwise take the screenshots however the project allows, then from its root run `python "<harness>/harness/grid.py" home.png settings.png` and use the printed link.
- The final image is for the user. Don't open it just to wrap up. Name any screen you couldn't capture.
