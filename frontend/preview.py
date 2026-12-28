"""Local preview with the existing API on the same origin."""
from pathlib import Path

from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.main import create_app

frontend = Path(__file__).parent
app = create_app()
app.mount("/assets", StaticFiles(directory=frontend / "assets"))


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(frontend / "index.html")
