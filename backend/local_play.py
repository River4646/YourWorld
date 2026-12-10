"""Access for the two playtest pages on an explicitly enabled loopback server."""

from fastapi.responses import FileResponse, HTMLResponse

from backend.config import ROOT, settings


LOCAL_PLAY_HEADER = "x-yourworld-local-play"


def direct_local_play(request):
    port = getattr(request.app.state, "local_play_port", None)
    if port is None or (settings().app_mode, settings().app_profile) != ("local", "demo"):
        return False
    host = f"127.0.0.1:{port}"
    if (
        request.client is None or request.client.host != "127.0.0.1"
        or request.scope.get("server") != ("127.0.0.1", port)
        or request.scope.get("scheme") != "http"
        or request.headers.getlist("host") != [host]
        or any(name in ("forwarded", "x-real-ip") or name.startswith("x-forwarded-") for name in request.headers)
    ):
        return False
    origins = request.headers.getlist("origin")
    return origins == [f"http://{host}"] or (not origins and request.method == "GET")


def playtest_page(request, filename):
    path = ROOT / "frontend" / filename
    headers = {"Cache-Control": "no-store"}
    if direct_local_play(request):
        html = path.read_text(encoding="utf-8")
        return HTMLResponse(html.replace("<body>", '<body data-local-play="true">', 1), headers=headers)
    return FileResponse(path, headers=headers)
