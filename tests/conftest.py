"""Gemeinsam für alle Prüfungen: nie die Modellliste aus dem Netz holen, nie die echte ~/Library anfassen."""
import os

os.environ.setdefault("KAI_KI_OHNE_LISTE", "1")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
