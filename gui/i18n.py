"""English/German user interface texts (simple dictionary translation).

English is the source language: every visible text is written in English
and passed through :func:`tr`. With the language set to "de", ``tr`` looks
the text up in :data:`GERMAN` and falls back to English for texts without
a translation. Element names come from the registry (``label_en``/``label_de``).

The language is chosen in View > Language and applied at the next start
(menus are built once).
"""

_language = "en"

LANGUAGES = {"en": "English", "de": "Deutsch"}


def set_language(lang):
    """Select "en" or "de" (anything else means English)."""
    global _language
    _language = lang if lang in LANGUAGES else "en"


def language():
    return _language


def tr(text):
    """The text in the current language."""
    if _language == "de":
        return GERMAN.get(text, text)
    return text


def label_of(spec):
    """Display name of an ElementSpec in the current language."""
    return spec.label_de if _language == "de" else spec.label_en


GERMAN = {
    # scale factor (the same name in both languages), placing dimensions, polygons and polylines
    "Scale factor": "Scale factor",
    "Click the points of %s one after the other. Right click finishes (also Enter or double click), "
    "Backspace removes the last point, Esc cancels.":
        "Punkte von %s nacheinander klicken. Rechtsklick schließt ab (auch Enter oder Doppelklick), "
        "Rücktaste entfernt den letzten Punkt, Esc bricht ab.",
    "Click: first point": "Klick: erster Punkt", "Click: next point": "Klick: nächster Punkt",
    "Right click: finish": "Rechtsklick: fertigstellen",
    "Right click: finish (from %d points)": "Rechtsklick: fertigstellen (ab %d Punkten)",
    "Esc: cancel": "Esc: abbrechen",
    "%s: at least %d points are needed.": "%s: Es sind mindestens %d Punkte nötig.",
    "%s: click the two measured points (or drag), then click on the side and at the distance for "
    "the dimension line. Esc cancels.":
        "%s: die beiden Messpunkte klicken (oder ziehen), dann auf der Seite und im Abstand der "
        "Maßlinie klicken. Esc bricht ab.",
    "Click: place the dimension line here": "Klick: Maßlinie hier platzieren",
    "Extension lines: %s": "Maßhilfslinien: %s",
    # element categories (registry.CATEGORIES)
    "Supports": "Lager", "Members": "Bauteile", "Joints": "Verbindungen", "Loads": "Lasten",
    "Internal forces & stresses": "Schnittgrößen & Spannungen",
    "Springs & dampers": "Federn & Dämpfer", "Machine elements": "Maschinenelemente",
    "Cross-sections": "Querschnitte", "Dimensions & annotation": "Bemaßung & Beschriftung",
    "Primitives": "Grundformen",
    "Tools": "Werkzeuge", "Group": "Gruppe", "Type": "Typ",
    "Agents cannot connect: %s": "Agenten können sich nicht verbinden: %s",
    "Agents cannot connect": "Agenten können sich nicht verbinden",
    # menus
    "&File": "&Datei", "&Edit": "&Bearbeiten", "&View": "&Ansicht", "&Arrange": "An&ordnen",
    "&Insert": "&Einfügen", "&Help": "&Hilfe", "Agent": "Agent",
    "&New": "&Neu", "&Open...": "Ö&ffnen...", "&Save": "&Speichern",
    "Save &As...": "Speichern &unter...", "Open &Recent": "&Zuletzt geöffnet",
    "Clear list": "Liste leeren", "&Export...": "&Exportieren...",
    "Import Python Script...": "Python-Skript importieren...",
    "Export Python Script...": "Als Python-Skript exportieren...",
    "Sketch &Settings...": "Skizzen-&Eigenschaften...", "&Quit": "&Beenden",
    "&Undo": "&Rückgängig", "&Redo": "&Wiederholen", "Undo %s": "Rückgängig: %s",
    "Redo %s": "Wiederholen: %s", "Cu&t": "&Ausschneiden", "&Copy": "&Kopieren",
    "&Paste": "&Einfügen", "&Duplicate": "&Duplizieren", "&Delete": "&Löschen",
    "Select &All": "&Alles auswählen", "Select &None": "Auswahl &aufheben",
    "Rotate 90° CCW": "90° gegen Uhrzeigersinn drehen", "Rotate 90° CW": "90° im Uhrzeigersinn drehen",
    "Rotate by...": "Drehen um...", "Bring to &Front": "In den &Vordergrund",
    "Bring &Forward": "Eine Ebene nach &vorne", "Send &Backward": "Eine Ebene nach &hinten",
    "Send to Bac&k": "In den &Hintergrund", "&Group": "&Gruppieren", "&Ungroup": "Gruppierung &aufheben",
    "E&xplode Component": "Element in Grundformen &zerlegen", "Align": "Ausrichten",
    "Align Left": "Links ausrichten", "Align Right": "Rechts ausrichten",
    "Align Top": "Oben ausrichten", "Align Bottom": "Unten ausrichten",
    "Center Horizontally": "Horizontal zentrieren", "Center Vertically": "Vertikal zentrieren",
    "Distribute Horizontally": "Horizontal verteilen", "Distribute Vertically": "Vertikal verteilen",
    "Zoom &In": "Ver&größern", "Zoom &Out": "Ver&kleinern", "Zoom to &Fit": "&Alles zeigen",
    "Zoom to &Selection": "&Auswahl zeigen", "Actual Size": "Originalgröße",
    "Show &Grid": "&Raster anzeigen", "Snap to Grid": "Am Raster einrasten",
    "Snap to Objects": "An Objekten einrasten", "Grid Spacing...": "Rasterweite...",
    "Language": "Sprache", "Panels": "Fenster", "Keep Tool Active": "Werkzeug aktiv lassen",
    "Select": "Auswählen", "Select tool": "Auswahlwerkzeug",
    "Editor Manual": "Editor-Handbuch", "About": "Über",
    # docks
    "Library": "Bibliothek", "Objects": "Objekte", "Properties": "Eigenschaften",
    "Code": "Code", "History": "Verlauf",
    # library
    "Search elements...": "Elemente suchen...",
    "Click to place, drag onto the canvas, or double-click to place in the middle.":
        "Klicken zum Platzieren, auf die Zeichenfläche ziehen oder doppelklicken (Mitte).",
    # property panel
    "Nothing selected": "Nichts ausgewählt", "Sketch": "Skizze", "Name": "Name",
    "Parameters": "Parameter", "Edit...": "Bearbeiten...", "New elements": "Neue Elemente",
    "Text height": "Texthöhe",
    "Line width": "Linienbreite", "Geometry": "Geometrie", "Annotation": "Beschriftung",
    "Style": "Darstellung", "Advanced": "Erweitert", "auto": "auto", "(mixed)": "(verschieden)",
    "%d objects selected": "%d Objekte ausgewählt",
    "Common parameters": "Gemeinsame Parameter", "Plain group": "Gruppe",
    "%d objects inside": "%d Objekte enthalten",
    "Unknown element type '%s' (kept as a group).": "Unbekannter Elementtyp '%s' (als Gruppe erhalten).",
    "Explode": "Zerlegen", "Points": "Punkte", "Add point": "Punkt hinzufügen",
    "Remove point": "Punkt entfernen", "More colours...": "Weitere Farben...",
    # code panel
    "Apply": "Übernehmen", "Revert": "Verwerfen",
    "Code edited - Apply (Ctrl+Enter) to change the sketch, or Revert.":
        "Code geändert - Übernehmen (Strg+Enter) ändert die Skizze, Verwerfen stellt ihn wieder her.",
    "The sketch changed while you edited the code; Apply replaces it with the code's result.":
        "Die Skizze hat sich beim Bearbeiten geändert; Übernehmen ersetzt sie durch das Ergebnis des Codes.",
    "Applied.": "Übernommen.", "No change.": "Keine Änderung.",
    # history
    "Undo history (click a step to go back to it)": "Verlauf (Klick auf einen Schritt springt dorthin)",
    "(start)": "(Anfang)",
    # agent panel
    "Agent level": "Agenten-Stufe", "Connected agents": "Verbundene Agenten",
    "Activity": "Aktivität", "Undo last agent edit": "Letzte Agenten-Änderung rückgängig",
    "Clear": "Leeren", "Notes from the agent": "Hinweise des Agenten",
    "Marks": "Markierungen", "Dismiss": "Ausblenden", "Clear all": "Alle entfernen",
    "Connect an agent": "Agent verbinden", "Copy command line": "Befehlszeile kopieren",
    "Copy for Claude Code": "Für Claude Code kopieren",
    "Copy for Claude Desktop": "Für Claude Desktop kopieren",
    "off": "aus", "look": "ansehen", "steer": "lenken", "edit": "bearbeiten",
    "Agents get no answer.": "Agenten erhalten keine Antwort.",
    "Agents may read the sketch and get pictures.": "Agenten dürfen die Skizze lesen und Bilder abrufen.",
    "Also select, zoom, mark and leave notes.": "Zusätzlich auswählen, zoomen, markieren, Hinweise geben.",
    "Also change the sketch (each change can be undone), save, export and open files, and run "
    "Python scripts in the editor with your rights - not a sandbox.":
        "Zusätzlich die Skizze ändern (jede Änderung lässt sich rückgängig machen), Dateien speichern, "
        "exportieren und öffnen und Python-Skripte im Editor mit Ihren Rechten ausführen - keine "
        "abgeschottete Umgebung.",
    "done": "erledigt", "refused": "abgelehnt", "error": "Fehler",
    "Internal error: %s - the editor goes on; details in %s. Save your work.":
        "Interner Fehler: %s - der Editor läuft weiter; Einzelheiten in %s. Bitte speichern Sie Ihre Arbeit.",
    "Agents are not available in this installation: %s":
        "Agenten sind in dieser Installation nicht verfügbar: %s",
    "No agent connected.": "Kein Agent verbunden.", "Agent connected: %s": "Agent verbunden: %s",
    "Time": "Zeit", "Tool": "Werkzeug", "Summary": "Beschreibung", "Outcome": "Ergebnis",
    "Copied to the clipboard.": "In die Zwischenablage kopiert.",
    # dialogs and messages
    "Unsaved changes": "Ungespeicherte Änderungen",
    "Save the changes to '%s'?": "Änderungen an '%s' speichern?",
    "Open Sketch": "Skizze öffnen", "Save Sketch": "Skizze speichern",
    "Export Sketch": "Skizze exportieren", "Import Python Script": "Python-Skript importieren",
    "Export Python Script": "Als Python-Skript exportieren",
    "The file was repaired while loading": "Die Datei wurde beim Laden repariert",
    "Cannot open file": "Datei kann nicht geöffnet werden",
    "Cannot save file": "Datei kann nicht gespeichert werden",
    "Export failed": "Export fehlgeschlagen", "Exported to %s": "Exportiert nach %s",
    "Saved %s": "Gespeichert: %s", "Script error": "Fehler im Skript",
    "Recover unsaved work": "Ungespeicherte Arbeit wiederherstellen",
    "The editor was not closed properly. Recover the sketch '%s' from %s? "
    "(No deletes the recovery file.)":
        "Der Editor wurde nicht ordnungsgemäß beendet. Skizze '%s' vom %s wiederherstellen? "
        "(Nein löscht die Wiederherstellungsdatei.)",
    "Rotate": "Drehen", "Angle in degrees (counter-clockwise):": "Winkel in Grad (gegen den Uhrzeigersinn):",
    "Grid spacing in sketch units:": "Rasterweite in Skizzeneinheiten:",
    "Language changes take effect after a restart.": "Die Sprache wird nach einem Neustart umgestellt.",
    "Sketch settings": "Skizzen-Eigenschaften",
    "Free parameters of the sketch (name and value):": "Freie Parameter der Skizze (Name und Wert):",
    "Add": "Hinzufügen", "Remove": "Entfernen", "Value": "Wert",
    "Click to place %s. Esc: back to Select.": "Klicken, um %s zu platzieren. Esc: zurück zu Auswählen.",
    "Drag along the span to place %s (or click). Esc: back to Select.":
        "Entlang der Spannweite ziehen, um %s zu platzieren (oder klicken). Esc: zurück zu Auswählen.",
    "Click start point and end point (or drag) of %s. Shift: 15° steps.":
        "Anfangs- und Endpunkt von %s klicken (oder ziehen). Umschalt: 15°-Schritte.",
    "Agent: %s": "Agent: %s", "Recovered sketch": "Wiederhergestellte Skizze",
    # direct manipulation on the canvas (handles, frame, rotating)
    "Drag to resize, the proportions stay. Fixed: %s (Shift: %s). Alt: without steps.":
        "Ziehen ändert die Größe, die Proportionen bleiben. Fest: %s (Umschalt: %s). "
        "Alt: ohne Stufen.",
    "Fixed: %s": "Fest: %s", "reference point": "Bezugspunkt",
    "opposite corner": "gegenüberliegende Ecke", "centre": "Mitte",
    # files on drives and servers that do not answer
    "Looking for %s ...": "Suche %s ...", "File not reachable": "Datei nicht erreichbar",
    "%s\n\nThe drive or server of this file does not answer.":
        "%s\n\nDas Laufwerk oder der Server dieser Datei antwortet nicht.",
    "Remove the file from the list of recent files?":
        "Die Datei aus der Liste „Zuletzt geöffnet“ entfernen?",
    "Drag to rotate. Shift: 15° steps, Alt: free.":
        "Ziehen dreht. Umschalt: 15°-Schritte, Alt: frei.",
    "Drag to change: %s": "Ziehen ändert: %s",
    "Drag this end, the other one stays. Shift: 15° steps, Alt: free.":
        "Dieses Ende ziehen, das andere bleibt stehen. Umschalt: 15°-Schritte, Alt: frei.",
    "Drag this corner.": "Diese Ecke ziehen.",
    "Drag to move the point.": "Ziehen verschiebt den Punkt.",
    "Length = %s   Angle = %s°": "Länge = %s   Winkel = %s°",
    "Size × %s": "Größe × %s",
}
