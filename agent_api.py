"""Contract between the editor window and the agent bridge.

Two parts of the program meet here and are written independently:

* The **editor** (``gui/``) implements :class:`EditorHost`: everything an agent
  may see or do in a window, as plain Python methods that are called on the GUI
  thread.
* The **agent bridge** (``agent_bridge.py``) implements :class:`AgentBridge`:
  it listens for the MCP server process, checks the level the user allows,
  calls the host, and keeps the activity list that the editor shows.

The MCP server (``mcp_server.py``) is a separate stdio process that talks to
the bridge; it never imports Qt and never touches a host directly.

Rule taken from the author's other projects (UST doc 11, rule A9): an agent is
a client like the user. No capability exists only for the agent, what it
changes is shown, says who did it and can be undone by the user.

Nothing in this module imports Qt.
"""

from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

# --- Levels -------------------------------------------------------------------

#: What the user allows an agent to do, lowest to highest. Each level includes
#: the ones before it.
#:
#: ``off``    the bridge answers nothing but "the user has switched agents off"
#: ``look``   read the sketch, the selection and the view; get pictures
#: ``steer``  also change what the user sees: selection, zoom, marks, notes
#: ``edit``   also change the sketch (every change is one undo step named after
#:            the agent), run scripts against it, save and export
LEVELS: Tuple[str, ...] = ("off", "look", "steer", "edit")

#: Level of a new installation. Changes are always undoable and shown, so the
#: default lets an agent edit; the user lowers it in the Agent panel.
DEFAULT_LEVEL = "edit"


def level_allows(current: str, needed: str) -> bool:
    """Return True if the level ``current`` includes the level ``needed``.

    Args:
        current: The level the user has set, one of :data:`LEVELS`.
        needed: The level an action needs, one of :data:`LEVELS` except "off".

    Raises:
        ValueError: If either name is not a level.
    """
    for name in (current, needed):
        if name not in LEVELS:
            raise ValueError(f"unknown agent level {name!r}; the levels are {', '.join(LEVELS)}")
    return LEVELS.index(current) >= LEVELS.index(needed)


# --- What the editor provides -------------------------------------------------

class EditorHost:
    """One editor window as an agent sees it. Implemented by the main window.

    Every method is called on the GUI thread (the bridge takes care of that)
    and must return quickly. Coordinates are sketch units with y pointing up,
    the same numbers the library API uses. Ids are the document's object ids
    (``SketchDocument``). Methods raise ``ValueError`` with a complete,
    actionable message for bad arguments (unknown id: name it and say how to
    list the ids); the bridge turns that into the agent's answer.

    A headless implementation (no window, an offscreen scene) must be possible:
    do not assume a visible widget in the signatures.
    """

    # -- document ---------------------------------------------------------

    @property
    def document(self):
        """The window's current ``SketchDocument``. All edits go through it,
        with ``author="agent"``; the editor refreshes itself from the
        document's change notifications, so the bridge never calls a refresh.
        The object changes when a file is opened or a new sketch is started.
        """
        raise NotImplementedError

    def state(self) -> Dict[str, Any]:
        """Describe what the user has in front of them. JSON-serialisable.

        Returns a dict with at least:
            ``file``       absolute path of the open file or None
            ``name``       name of the sketch
            ``dirty``      True if there are unsaved changes
            ``revision``   the document's revision
            ``n_objects``  number of top-level objects
            ``selection``  list of selected object ids, in selection order
            ``view``       ``{"x0","y0","x1","y1"}`` visible rectangle in sketch
                           units and ``"pixels_per_unit"``
            ``tool``       the active tool, e.g. ``"select"`` or
                           ``"place:force"``
            ``marks``      the agent marks currently shown (see ``set_marks``)
            ``undo``       label of the step Ctrl+Z would undo, or None
            ``redo``       label of the step Ctrl+Y would redo, or None
        """
        raise NotImplementedError

    def open_file(self, path: str) -> None:
        """Open a sketch file (.msketch/.json) in this window, replacing the
        current document. Raises ``ValueError`` if the current document has
        unsaved changes (the agent must ask the user or save first) or the file
        cannot be read."""
        raise NotImplementedError

    def new_sketch(self, name: str = "Sketch") -> None:
        """Start an empty sketch. Raises ``ValueError`` on unsaved changes."""
        raise NotImplementedError

    def save(self, path: Optional[str] = None) -> str:
        """Save the document; ``path=None`` saves to the open file.

        Returns the absolute path written. Raises ``ValueError`` if no path is
        given and the sketch was never saved. Never opens a dialog.
        """
        raise NotImplementedError

    def export(self, path: str, dpi: int = 300) -> str:
        """Export the sketch as the user would get it from File > Export:
        ``.pdf``, ``.svg``, ``.png`` or ``.jpg`` by extension, without
        selection frames, grid or marks. Returns the absolute path written."""
        raise NotImplementedError

    # -- what the user sees (level "steer") -------------------------------

    def set_selection(self, ids: Sequence[str]) -> None:
        """Select exactly these objects (empty: clear the selection). The
        property panel and the object tree follow, as for a click."""
        raise NotImplementedError

    def set_view(self, rect: Optional[Tuple[float, float, float, float]] = None,
                 ids: Optional[Sequence[str]] = None, margin: float = 0.15) -> Dict[str, float]:
        """Scroll and zoom the viewport.

        Args:
            rect: ``(x0, y0, x1, y1)`` in sketch units to show completely.
            ids: Objects to show completely (used when ``rect`` is None).
            margin: Free border around the target as a fraction of its size.

        With neither ``rect`` nor ``ids`` the whole sketch is fitted.
        Returns the visible rectangle afterwards, as in ``state()["view"]``.
        """
        raise NotImplementedError

    def set_marks(self, marks: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Replace the agent's marks: highlights and short notes drawn over the
        sketch so the agent can point at things. They are not part of the
        sketch, are never exported, and the user can dismiss each one.

        Each mark is a dict:
            ``id``      optional string; generated if missing
            ``target``  an object id to frame, OR
            ``point``   ``[x, y]`` in sketch units, OR
            ``rect``    ``[x0, y0, x1, y1]`` in sketch units
            ``text``    optional short note shown next to it (plain text)
            ``color``   optional, default an orange that no sketch uses

        Returns the marks as stored (with ids). An empty list clears them.
        """
        raise NotImplementedError

    def show_note(self, text: str) -> None:
        """Show a dismissable message of the agent to the user, not tied to a
        place in the sketch (a line in the Agent panel and the status bar)."""
        raise NotImplementedError

    # -- pictures (level "look") ------------------------------------------

    def picture(self, what: str = "view", rect: Optional[Tuple[float, float, float, float]] = None,
                width: int = 1200, show_ids: bool = False, show_grid: bool = False,
                show_selection: bool = True, show_marks: bool = True) -> Dict[str, Any]:
        """Render what the user sees, for an agent that cannot see the screen.

        Args:
            what: ``"view"`` the current viewport as the user sees it,
                  ``"sketch"`` the whole sketch fitted, ``"rect"`` the
                  rectangle given in ``rect``.
            rect: ``(x0, y0, x1, y1)`` in sketch units, for ``what="rect"``.
            width: Width of the image in pixels (clamped to 200..3000); the
                   height follows from the aspect ratio.
            show_ids: Draw each top-level object's id next to it, so the agent
                      can connect the picture with ``document.describe()``.
            show_grid: Draw a coordinate grid with labelled axes in sketch
                       units, so the agent can read off positions.
            show_selection: Draw the selection frames.
            show_marks: Draw the agent marks.

        Returns:
            ``{"png": bytes, "width": int, "height": int,
               "rect": {"x0","y0","x1","y1"}}`` where ``rect`` is the sketch
            rectangle the image covers (so pixel ↔ sketch conversion is exact).
        """
        raise NotImplementedError


# --- What the bridge provides -------------------------------------------------

class AgentBridge:
    """The editor's side of the connection to MCP server processes.

    Created once per editor process with the host; the editor's Agent panel is
    built on these members only. Implemented in ``agent_bridge.py``, which
    offers the one entry point the editor uses::

        from MechanicsSketches.agent_bridge import create_bridge
        bridge = create_bridge(host)      # host: an EditorHost
        bridge.start()                    # after the window exists
        ...
        bridge.stop()                     # in closeEvent

    The editor must keep working when that import fails (module missing in a
    stripped copy): the Agent panel then says that agents are not available.
    The bridge calls the host only on the GUI thread; with no Qt event loop
    (tests, headless use) ``create_bridge(host, invoke=f)`` takes a function
    ``f(callable) -> result`` that runs the call wherever the host lives.
    """

    def start(self) -> None:
        """Start listening and write the discovery file. Safe to call once."""
        raise NotImplementedError

    def stop(self) -> None:
        """Stop listening and remove the discovery file (on window close)."""
        raise NotImplementedError

    @property
    def level(self) -> str:
        """The level the user allows, one of :data:`LEVELS`."""
        raise NotImplementedError

    def set_level(self, level: str) -> None:
        """Set the level. Only the editor's UI calls this; no request from an
        agent can change it. The bridge persists it in the settings."""
        raise NotImplementedError

    def connected_agents(self) -> List[Dict[str, Any]]:
        """Agents connected right now: ``[{"name", "since", "calls"}]``."""
        raise NotImplementedError

    def activity(self) -> List[Dict[str, Any]]:
        """The newest agent actions, newest last, at most 200:
        ``[{"time", "agent", "tool", "summary", "level", "outcome",
        "revision"}]`` where ``outcome`` is ``"done"``, ``"refused"`` or
        ``"error"`` and ``revision`` is the document revision an edit produced
        (None otherwise; the editor offers Undo for it while it is the last
        step)."""
        raise NotImplementedError

    def clear_activity(self) -> None:
        """Empty the activity list (the user's button in the Agent panel)."""
        raise NotImplementedError

    def subscribe(self, callback: Callable[[str], None]) -> None:
        """Call ``callback(kind)`` on the GUI thread whenever something the
        Agent panel shows has changed; ``kind`` is ``"activity"``,
        ``"agents"`` or ``"level"``."""
        raise NotImplementedError

    def mcp_command(self) -> Dict[str, Any]:
        """How to connect an agent to this installation, for the panel's copy
        buttons.

        Returns:
            ``{"command": str, "args": [str], "line": str,
               "claude_code": str, "json": str}`` — ``line`` is the complete
            command line of the MCP server (the interpreter that runs this
            editor with ``python.exe`` instead of ``pythonw.exe``, ``-I`` in an
            installed copy, ``-m MechanicsSketches.mcp_server``),
            ``claude_code`` the ``claude mcp add mechanics-sketches -- ...``
            line, ``json`` the ``{"mcpServers": {...}}`` text for Claude
            Desktop's configuration file.
        """
        raise NotImplementedError
