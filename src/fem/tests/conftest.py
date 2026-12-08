import os

# Draw plots off-screen during tests (no windows pop up).
os.environ.setdefault("MPLBACKEND", "Agg")
